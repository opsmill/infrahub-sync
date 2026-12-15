# docs: rewrite the Nautobot adapter page

## Why

A reader who connects Nautobot could not find out from the adapter page which Nautobot versions the adapter reads, how to install it, which settings it accepts, or what to do when a sync fails. The page offered a Nautobot 1.x schema and example that the adapter cannot read, and linked only V2 `config.yml` files that registration refuses. After this change, the page states what the adapter reads, what a reader needs before the first sync, every setting with its default, an example mapping with Nautobot's own field names, the limits, and a troubleshooting table. It links a new 3.0 example sync configuration.

Pattern: one reference page with short how-to sections, on the adapter template of the documentation plan.

Out of scope (deferred):

- The page "Prepare the Infrahub schema" does not exist yet. The page links the schema file and the section "Load an example schema into Infrahub" of `integrations/overview.mdx` until it does.
- The V2 examples `examples/nautobot-v1_to_infrahub/` and `examples/nautobot-v2_to_infrahub/` are unchanged; all examples are to be redone and renamed later.
- The Nautobot first-sync tutorial (`get-started/nautobot-to-existing-infrahub.mdx`) still names "configuration package" and links the V2 example; the documentation plan replaces it with "Run your first sync".
- `reference/schema-mapping.mdx` line 461 still points readers to `examples/nautobot-v1_to_infrahub/`, which the adapter cannot read.

## What changed

**Sidebar placement:** Integrations > Nautobot adapter (unchanged).

| File | Type | Change |
| --- | --- | --- |
| `docs/docs/integrations/nautobot.mdx` | Reference with short how-to sections | Rewritten |
| `examples/nautobot_to_infrahub/package.yml` | Example sync configuration | New: the V2 `nautobot-v2_to_infrahub/config.yml` converted to the 3.0 format, naming the stored credentials `nautobot-token` and `infrahub-token`, with `depth: 1` because three fields read nested records (`provider.slug`, `type.label`, `mode.label`) |
| `examples/nautobot_to_infrahub/config.yml` | Configuration body | New: the `configuration` body of `package.yml`, as every 3.0 example holds it (`tests/cli/test_parity_and_closure.py` lines 483-491 require it) |
| `tests/data/declaration_parity/findings.json` | Test baseline | One entry added, `example/nautobot_to_infrahub`, because the parity test reads every `examples/*/package.yml` (`tests/configuration/test_declaration_parity.py` lines 280-287 and 344-345); no other entry changed |
| `docs/docs/deploy/install/platforms-and-limits.mdx` | Concept | Line 32: the link to `#configuration-parameters` now points to `#settings` |

Sections of the page, in order: opening (what the adapter reads, and the two guides for migrating and for running side by side), Direction, Requirements (anchor `#requirements` kept for its two inbound links), Stored credential, Example sync configuration, Settings, Example mapping, Limits, Troubleshooting, Related pages.

Facts verified against the implementation:

- Source role only, refused as destination with `adapter-role-mismatch`: `adapters/nautobot/infrahub-sync-adapter.json` lines 6-8 in `opsmill/infrahub-sync-adapters` at `ed49176` (version 1.0.1); `infrahub_sync/configuration/validation.py` lines 65 and 464-472.
- Nautobot 1.x is not read: the adapter locks `pynautobot` 2.7.2 (`adapters/nautobot/uv.lock` lines 605-606), which refuses an API version below 2.0 (`pynautobot/core/api.py` lines 135-139).
- Every page of an endpoint is read, five requests at a time: adapter `adapter.py` lines 106 and 178; `pynautobot/core/query.py` lines 318-372. Retries on 429, 500, 502, 503 and 504, three times: `adapter.py` line 106; `pynautobot/core/api.py` lines 42-43 and 102-108.
- Settings `url`, `verify_ssl` (default `true`), `depth` (0 to 10, not sent by default); any other key gives `undeclared-setting`: declaration lines 9-14; `adapter.py` lines 55-76, 98-107; `validation.py` lines 55-57, 255-281, 310-339, 489-494.
- `verify_ssl: false` stays off when the deployment sets a CA bundle: `infrahub_sync/adapters/utils.py` lines 11-30.
- One credential field, `token`, sent as `Authorization: Token <value>`: declaration lines 15-23; `adapters/nautobot/tests/test_nautobot_client_settings.py` line 88; `docs/docs/integrations/credentials.mdx` line 92. `token` in `settings`: refused at parse time beside `credential` (`infrahub_sync/configuration/models.py` lines 241-260), `inline-credential-value` otherwise (`validation.py` lines 71 and 284-307).
- Reference resolution and `peer_not_found_in_source`: `adapter.py` lines 180-222; `infrahub_sync/plan/problems.py` line 88.
- Every plan reads every record: `docs/docs/reference/incremental-extraction.mdx` lines 14-25.
- Failure types for 401, 403, TLS, timeout and connection errors: `infrahub_sync/service/failure_cause.py` lines 195-200 and 252-273.
- The Generic REST API adapter reads only the first page: `docs/docs/integrations/genericrestapi.mdx` line 27.
- `runs show` prints the failure type of a failed stage: `infrahub_sync/cli.py` lines 1917-1936 and 2696.
- Plans record deletions and applying does not execute them: `get-started/nautobot-to-existing-infrahub.mdx` lines 407-408; `deploy/install/platforms-and-limits.mdx` line 48.

## How to review

### What needs reviewer attention

- **`docs/docs/integrations/nautobot.mdx`, all lines.** The page is rewritten; no paragraph is carried over unchanged.
- **`examples/nautobot_to_infrahub/package.yml`.** Converted with the conversion code of `infrahub-sync configs convert`, then renamed to `from-nautobot`. Its `InfraAutonomousSystem` entry reads `plugins.bgp.autonomous-systems`, which needs a Nautobot app that serves `/api/plugins/bgp/`; the header comment says so.
- **Requirements, `status` and `role`.** The statement that every location and device needs a `status`, and every device a `role`, comes from the Nautobot tutorial (`get-started/nautobot-to-existing-infrahub.mdx` lines 36-39), not from code.
- **Install commands.** An administrator records the adapter source (`managing-adapters.mdx` lines 27-37); an Adapter Manager or an administrator installs the version.
- **`tests/data/declaration_parity/findings.json`.** The baseline entry was written by calling the test module's own `_package_result` inside a pytest run; the module's write switch (`INFRAHUB_SYNC_WRITE_DECLARATION_PARITY=1`) rewrote every entry differently in a local run and was not used.

### Open questions for the reviewer or SME

- [ ] **Release tag of the adapter.** The install command uses `--ref v1.0.1`, the tag form of `managing-adapters.mdx`. Please confirm the tag name once `opsmill/infrahub-sync-adapters` publishes it (MDX comment `TODO(release)` in the page).
- [ ] **Nautobot permissions of the token's user.** The page says the user must read every mapped endpoint. Airbyte's connector pages list the exact scopes a token needs. Please supply the Nautobot permissions, or confirm this stays general.
- [ ] **Failure type for three errors.** Which failure type `runs show` reports for an invalid mapping path, a Nautobot 1.x server and an invalid `depth` (`failure_cause.py` lines 351-378 fall back to `internal_error`).
- [ ] **HTTP status of Nautobot for a wrong token and a missing permission.** The troubleshooting rows name the status (401 gives `token_rejected`, 403 gives `permission_missing`), not the Nautobot cause.
- [ ] **Changelog fragment.** `AGENTS.md` asks for a news fragment on every pull request; this one adds a user-visible example. Add `changelog/+nautobot-example-package.added.md`, or apply `ci/skip-changelog`.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files`), no broken links or anchors reported.
- Lint: rumdl reports no issues in the two changed pages; it skips `dev/specs/` by its exclude patterns. Vale reports 0 errors and 0 warnings on `nautobot.mdx`, and one warning on `platforms-and-limits.mdx` line 21, a heading this change does not touch. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`): one match, `simple` inside the adapter's error message, quoted as code on the Limits line. `yamllint` passes on both example files.
- Example package: parsed and validated offline with `parse_configuration_package` and `collect_findings`, using the Nautobot declaration of the test fixtures (version 1.0.0, identical to 1.0.1 apart from the version): 0 findings. Not compared with the Infrahub example schema, and `infrahub-sync configs check` was not run, because it needs a running Sync API.
- Tests: the tests that read `examples/` pass, run in two groups because one combined invocation fails to find the `sync_api` fixture of `tests/cli/` (51 errors, which also pass on their own): `tests/cli/test_parity_and_closure.py` and `tests/cli/test_convert_command.py` (125 passed); `tests/configuration/test_declaration_parity.py`, `test_conversion_examples.py`, `test_conversion_secrets.py`, `tests/test_generated_examples.py`, `tests/image/test_build_context.py`, `tests/test_dependency_graph.py`, `tests/test_workflow_contracts.py`, `tests/product_store/test_run_bundle.py` and `tests/demo` (781 passed). The full unit tier was not run.
- Step 9 audit: factual pass against the code (corrected: retries, credential link titles, who records an adapter source, the `status` and `role` wording; restored the limit on deletions), placement pass, customer-data pass (no customer names, people, real hostnames or addresses; `demo.nautobot.com` is the public Nautobot demo kept from the V2 example), voice failure modes, terminology, corrections ledger (no user corrections), overview content, thin input.
- Subject walk: 101 lines, 14 rewritten. Verb walk: 44 lines, 3 replaced or removed. Both in `dev/specs/docs/integrations-nautobot.checks.md`.
- Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, decision-rules, overview-page-content, single-page-merge, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, _checklist, step-5-sidebar, step-6-build-verify, step-7-redirects, step-8-cross-reference, audit-rigor, spec-drift, step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push.

## Impact & rollout

- **Backward compatibility:** no URL changed. The anchor `#configuration-parameters` is gone; its one inbound link is updated. `#requirements` is kept.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
