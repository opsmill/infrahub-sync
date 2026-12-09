Title: docs: rewrite the Cisco ACI adapter page

# Why

The Cisco ACI adapter page kept the V2 order. It described the vendor's product instead of what the adapter reads, documented environment variables that a registered sync does not use, and quoted troubleshooting behavior that the adapter code does not have. A reader could not tell from it which APIC classes the adapter reads, how to install the adapter, or what limits apply to a large fabric.

The rewrite puts the page on the template shared by every adapter page: what the adapter reads, direction, requirements, stored credential, example, settings, mapping, limits, troubleshooting.

Pattern: single page (reference with short how-to sections).

Out of scope (deferred):

- The example `examples/aci_to_infrahub/package.yml` hard-codes a city name for `LocationMetro` and `LocationBuilding` (lines 58-86). All examples are to be redone and renamed later, so the example is not changed here.
- The links to the example point to `feature/v3-develop`, as the other adapter pages do. Which branch the 3.0 pages link to is a decision for the whole Integrations section.
- The adapter code still reads `CISCO_APIC_URL`, `CISCO_APIC_USERNAME`, `CISCO_APIC_PASSWORD` and `CISCO_APIC_VERIFY` outside a registered sync (`adapters/aci/infrahub_sync_aci/adapter.py` lines 213-220 in opsmill/infrahub-sync-adapters). The page no longer mentions them; removing them from the code is a separate change.

## What changed

**Sidebar placement:** Integrations > Cisco ACI adapter (unchanged, `docs/sidebars.ts` line 39).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/aci.mdx` | Reference with short how-to sections | What the adapter reads from an APIC, how to install it, the stored credential, settings, an example mapping with APIC attribute names, limits and troubleshooting |

Section by section:

- **Opening**: replaces "What is Cisco ACI?" with what the adapter reads (any APIC request path that returns an `imdata` list), a table of the classes the example maps, and what the example does not map.
- **Sync direction**: states what the declaration of version 1.0.1 lists (the source role) and the finding `adapter-role-mismatch`, instead of "source only".
- **Requirements**: installing the adapter from `adapters/aci` of opsmill/infrahub-sync-adapters, the APIC account, network access from the sync workers, and trusting a private certificate authority. Removes a duplicated sentence.
- **Stored credential**: unchanged in substance; CLI example and link to "Manage stored credentials".
- **Example sync configuration**: source and destination blocks from the example.
- **Settings**: a table with defaults and the validation rules for `url`, `api_endpoint` and `verify`.
- **Map APIC objects to Infrahub nodes**: the fabric node entry and the interface entry of the example, the `aci_device_name` filter, and how the device reference resolves. Replaces "Basic device mapping" and the separate Jinja filter section.
- **Limits**: new section.
- **Troubleshooting**: rebuilt from the adapter's failure paths.
- **Removed**: "Environment variables", the note on UTC login timestamps, and "General debugging".

What stayed the same:

- The page path and its URL. The redirect from `/adapters/aci` is unchanged.

## How to review

### What needs reviewer attention

- **`docs/docs/integrations/aci.mdx` lines 5-8: opening.** Line 5 states that any APIC path returning an `imdata` list can be mapped (`adapter.py` lines 244-258). Line 8, when to use the adapter, has no source and carries a TODO for the product owner.
- **Lines 132-140: Limits.** One GET per mapping entry with no paging parameters (`adapter.py` line 252); 30-second time limit and three retries on GET for 429 and 5xx (`adapter.py` lines 89-98, 128); fixed values of `false`, `0`, `""` and `[]` dropped (`adapter.py` lines 278-279); source IDs only for `fabricNode` objects (`adapter.py` lines 348-367, `infrahub_sync/__init__.py` lines 1012-1044); no deletes (`docs/docs/plan-and-apply/running-a-sync.mdx` lines 340-344).
- **Lines 142-169: Troubleshooting.** Each message comes from the adapter code; none was reproduced against an APIC. Three claims of the old page are corrected:
  - A login answer without `refreshTimeoutSeconds` makes the login fail (`adapter.py` line 109); the old page said the adapter logs in again.
  - The old page told readers to set `order`; Sync computes it (`examples/aci_to_infrahub/package.yml` lines 28-36).
  - The message "Unable to locate the node device" does not exist in either repository; a missing device is reported as `peer_not_found_in_source` (`running-a-sync.mdx` line 403).
- **Line 84: `verify` values.** From `tests/test_aci_verify_precedence.py` lines 108-121 in opsmill/infrahub-sync-adapters: a string with spaces around `false` keeps the check on.

### Open questions for the reviewer or SME

- [ ] **When to use the adapter** (line 8): confirm or correct the sentence. Nautobot SSoT's ACI page states the situation as importing what the APIC discovered instead of adding it manually.
- [ ] **APIC access** (TODO at line 29): which APIC role or security domain the account needs. The adapter logs in and sends only GET requests (`adapter.py` lines 100-110, 186-188).
- [ ] **Tag of version 1.0.1** (TODO at line 37): confirm the tag name in opsmill/infrahub-sync-adapters.
- [ ] **Large classes** (TODO at line 135): whether the APIC returns every object of a large class in one answer to a request with no paging parameters.
- [ ] **Worker log** (TODO at line 146): where a reader views the worker log of a 3.0 run, and whether DEBUG logging can be turned on.
- [ ] **Source IDs**: confirm the duplicate-identity limit for classes other than `fabricNode` (line 139), which is read from the code.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files`), with no broken link or anchor reported.
- Lint: `rumdl check docs/docs/integrations/aci.mdx`: no issues. Vale 1 error fixed (`Infrahub.spelling`, "subnets"), then 0 errors, 0 warnings. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`): no match.
- Step 9 audit: factual (each claim re-checked against `adapter.py` and the declaration on `main` of opsmill/infrahub-sync-adapters at `ed49176`, `validation.py`, `credentials.mdx`, `managing-adapters.mdx`, `running-a-sync.mdx`, `private-ca.mdx`), placement, customer data, voice failure modes, terminology, corrections ledger, overview page content, thin input.
- Subject walk: 83 sentences or clauses listed, 2 rewritten. Verb walk: 29 verbs listed, 1 replaced. Both in `dev/specs/docs/integrations-aci.checks.md`.
- Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, decision-rules, overview-page-content, single-page-merge, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, step-5-sidebar, step-6-build-verify, step-7-redirects, step-8-cross-reference, audit-rigor, spec-drift, step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push, _checklist.

## Impact & rollout

- **Backward compatibility:** no URL changed. No other page links to an anchor of this page.

## Checklist

- [ ] Changelog: not needed: documentation-only change
- [ ] I have reviewed AI generated content

🤖 Generated with [Claude Code](https://claude.com/claude-code)
