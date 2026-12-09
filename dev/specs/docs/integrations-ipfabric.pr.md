# docs: rewrite the IP Fabric adapter page

## Why

Until now the IP Fabric adapter page opened with the vendor's product description. It linked to a V2 `config.yml` that registration refuses and that holds an inline token. Its mapping example named `TemplateDeviceType`, which the example schema does not define. It did not state that the adapter reads only IP Fabric 8 servers and only the latest snapshot. After this change, the page says what the adapter reads, which IP Fabric version and deployment settings it needs, which credential to create, and how to start from a 3.0 example package that registration accepts. It also lists the limits that appear in the adapter code.

Pattern: single page, reference with short how-to sections, on the adapter template of the 3.0 documentation plan.

Out of scope (deferred):

- The IP Fabric row of "Choose an adapter" (`integrations/overview.mdx`:20) and the schema-loading steps, which the plan moves to a page named "Prepare the Infrahub schema". That page does not exist yet.
- The guide "Build inventory from IP Fabric or Slurp'it", which the plan lists as missing. This page does not link to it until it exists.
- `infrahub_sync/service/failure_cause.py`:201 lists `ipfabricsync` under `httpx`, but the locked `ipfabric` 8.2.0 library uses `niquests`. This goes to the backlog; no code changes in this PR.
- The V2 example `examples/ipfabric_to_infrahub/config.yml` is unchanged. The examples will be redone and renamed later.

## What changed

**Sidebar placement:** Integrations > IP Fabric adapter (unchanged, `docs/sidebars.ts`:43).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/ipfabric.mdx` | Reference with how-to sections | Rewritten. Sections: direction, requirements and install, the stored credential, example sync configuration, settings, example mapping, limits, troubleshooting. |
| `examples/ipfabric_to_infrahub_v3/package.yml`, `config.yml` | Example | New 3.0 sync configuration. Its source names the stored credential `ipfabric-token` and holds no token. The mapping is the V2 example's, with `ChoiceDeviceType` as in the example schema. |
| `tests/data/declaration_parity/findings.json` | Test baseline | Adds the entry for the new example. `test_every_example_with_a_package_is_in_the_set` requires one for every `examples/*/package.yml`. |

Content dropped from the old page: the vendor description, the developer import of the adapter project, the environment variables for running the adapter outside a registered sync, the download steps for the example schema, and the link to branch `001-adapters-workspace`.

What stayed the same: the requirements for the isolation package index, the processor types and the `noexec` mount, as `integrations/managing-adapters.mdx`:333–409 states them. No URL changed.

## How to review

### What needs reviewer attention

- **`ipfabric.mdx`:5–8: what the adapter reads, and when to choose it.** The second paragraph is reasoned from the plan and "Choose an adapter". No source describes the reader's situation, so an MDX comment marks it for confirmation.
- **`ipfabric.mdx`, "Requirements": IP Fabric 8 only.** The adapter locks `ipfabric` 8.2.0 (`adapters/ipfabricsync/uv.lock`:441–442 in `opsmill/infrahub-sync-adapters` at `ed49176`). That library raises `RuntimeError` when the server's API major version differs from its own (`ipfabric/auth.py`:361–364 in the 8.2.0 package).
- **`ipfabric.mdx`, install command:** written with `--ref v1.0.1`, following `managing-adapters.mdx`:154–160. The tag is not published yet, and an MDX comment marks it.
- **`ipfabric.mdx`, "Limits":** each item is from `adapters/ipfabricsync/infrahub_sync_ipfabricsync/adapter.py` at `ed49176`:
    - the snapshot, fixed to `$last` (lines 69–75);
    - the three built-in row filters (lines 29–33 and 86);
    - `id` as the row identifier (line 92);
    - `speed` divided by 1000 (lines 103–104);
    - list references not set (lines 128–131, test `test_ipfabric_list_valued_reference_field_is_left_unset`);
    - `duplicate_source_identity` (lines 77–83).

  The timeout default is the library's (`ipfabric/api.py`:70 and 95). The statement on deletes is from `plan-and-apply/running-a-sync.mdx`:340–344.
- **`ipfabric.mdx`, "Example mapping":** a reference that finds no peer leaves the relationship unchanged (`adapter.py`:133–138; test `test_ipfabric_peer_missing_resolves_to_none_and_is_not_emptied`).
- **`examples/ipfabric_to_infrahub_v3/`:** validated by the test suite. Against the IP Fabric declaration it gives no finding. The only findings are `credential-not-found` and `credential-field-missing`, because the test environment has no stored credentials, as for the Slurp'it example.

### Open questions for the reviewer or SME

- [ ] **IP Fabric API permissions for the token:** which role, and read access to which tables. No source says. An MDX comment marks the place.
- [ ] **Private certificate authority:** whether the adapter trusts the certificates of `INFRAHUB_SYNC_CA_CERTIFICATES`. The Sync trust store sets `REQUESTS_CA_BUNDLE` (`infrahub_sync/service/trust_store.py`:3–18). `niquests` reads it only when its session has `trust_env` set and `verify` is `True` or `None` (`niquests/sessions.py`:1748–1757). No test covers it. An MDX comment marks the place.
- [ ] **Tag of adapter version 1.0.1** in `opsmill/infrahub-sync-adapters`: confirm the tag name at release.
- [ ] **Other `IPF_*` variables:** does a worker variable such as `IPF_TIMEOUT` change a registered sync? The adapter sets only `verify` and `snapshot_id` (`adapter.py`:69–74). The page does not mention these variables.
- [ ] **`speed` divided by 1000** for any field of that name: keep it documented as a limit, or fix it in the adapter?
- [ ] **Changelog:** this PR adds an example package and a test baseline entry, and changes no product behavior. Apply `ci/skip-changelog`, or ask for a fragment.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
uv run pytest tests/configuration/test_declaration_parity.py tests/cli/test_parity_and_closure.py -q
```

Verification:

- Build: `pnpm run build` printed `[SUCCESS] Generated static files in "build"`. `onBrokenLinks` is `throw`, so every internal link resolves.
- Tests: `tests/configuration/test_declaration_parity.py` and `tests/cli/test_parity_and_closure.py`, 378 passed. `test_documented_example_packages_use_and_parse_the_registry_envelope` checks that `package.yml` equals `config.yml` and that the docs name the package path.
- Lint:
    - `uv run rumdl check docs/docs/integrations/ipfabric.mdx`: no issues.
    - `vale docs/docs/integrations/ipfabric.mdx` (Vale 3.20.0): 0 errors, 0 warnings, 0 suggestions.
    - `yamllint` on the new example: no issues.
    - Manual word check for simple, simply, easy, easily and just: one match, inside the index address `…/isolation/simple/`; kept.
- Step 9 audit passes: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content, thin input. One sentence was corrected at Step 9: the worker gives the token to the adapter, not to IP Fabric.
- Subject walk: 64 sentences listed, 18 rewritten. Verb walk: 32 verbs listed, 3 replaced and 1 removed. Both are in `dev/specs/docs/integrations-ipfabric.checks.md`.
- Rules read:
    - Start: `gate-discipline`, `step-0-triage`, `step-0.5-detect-repo`.
    - Research: `step-1-preflight`, `step-2-audit`, `step-2.5-spec-review`, `step-2.7-content-audit`, `domain-lifecycles`, `no-customer-pii`, `corrections-ledger`.
    - Plan: `step-3-outline`, `docs-navigation-map`, `product-terminology`, `decision-rules`, `overview-page-content`, `single-page-merge`.
    - Draft: `step-4-create-files`, `voice-and-tone`, `actors-and-causality`, `right-altitude`, `explain-and-describe`, `steps-vs-sections`, `failure-modes`, `checking-prose`, `_checklist`.
    - Build: `step-5-sidebar`, `step-6-build-verify`, `step-7-redirects`, `step-8-cross-reference`.
    - Ship: `audit-rigor`, `spec-drift`, `step-9-pre-pr-audit`, `step-10-pr-description`, `step-11-lint-commit-push`.

## Impact & rollout

- **Backward compatibility:** No URLs changed. No page linked to an anchor of the old page. This repository has no redirects mechanism, so Step 7 does not apply.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
