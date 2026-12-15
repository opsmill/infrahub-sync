# docs: rewrite the NetBox adapter page

# Why

A reader who connects NetBox could not find, on one page, what the adapter reads, how to install
it, what token it needs, what NetBox calls each field, or what to do when a plan does not contain
the nodes they expect. The page also described a run that stops when a required relationship has no
peer, which the adapter tests contradict, and it listed environment variables that 3.0 does not use.
After this change the page follows the template of the other adapter pages: what the adapter reads
and when to choose it, direction, requirements, the stored token, an example configuration,
settings, mapping, limits and troubleshooting.

Pattern: single page (reference with short how-to sections). The path does not change.

Out of scope (deferred):

- Mapping guidance model by model, custom fields and VRF strategies: the planned page "Map NetBox
  and Nautobot data". This page links the NetBox patterns in the schema mapping reference until then.
- A table of NetBox features and their Infrahub equivalents: its own planned page.
- The example links point at `feature/v3-develop`. Examples are to be redone and renamed later, so
  the links stay until then.

## What changed

**Sidebar placement:** Integrations > NetBox adapter (unchanged, `docs/sidebars.ts:48`).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/netbox.mdx` | Reference with short how-to sections | What the adapter reads, installing version 1.0.1, the token, settings, mapping NetBox fields, limits, troubleshooting |
| `.vale/styles/Infrahub/sentence-case.yml` | Lint configuration | Adds `NetBox` to the sentence-case exceptions, so headings that name NetBox pass |

Section by section:

- **Opening**: replaces the vendor description of NetBox with what the adapter reads (any endpoint a mapping names, plugin endpoints included) and when to choose it.
- **Direction**: version 1.0.1 is a source only; validation refuses it as a destination with `adapter-role-mismatch` (`infrahub_sync/configuration/validation.py:464-474`; `adapters/netbox/infrahub-sync-adapter.json:6-8` in `opsmill/infrahub-sync-adapters`).
- **Requirements** (anchor `#requirements` kept): install commands from `opsmill/infrahub-sync-adapters`, the token's access, network access, the tested NetBox version. The link to the `001-adapters-workspace` branch is removed.
- **Store the NetBox token**: the `token` field, the v2 token format, no `Bearer` prefix.
- **Example sync configuration** and **Settings**: kept, with the validation findings for each setting. The paragraph about `NETBOX_*` environment variables and the Prefect remote run is removed.
- **Map NetBox records**: endpoint names, field paths, references, choice fields, custom fields, device statuses, with the racked-device entry from the example.
- **Limits** (new): full read on every plan, list attributes, filtered peers, records left out for a missing required peer, double read of a filtered peer kind, VRFs with the same name.
- **Troubleshooting** (new): validation findings and run failure types with their causes, and a `curl` check against the NetBox API.

What stayed the same:

- The page path and its redirect from `/adapters/netbox` (`docs/docusaurus.config.ts:132-133`).
- The `#requirements` anchor, which four links use.

## How to review

### What needs reviewer attention

- **`netbox.mdx`, "Limits", required peers.** The old page said the run stops; the adapter tests say the plan leaves the record out (`required_peer_excluded_by_filter`, `peer_not_found_in_source`) and the read continues (`adapters/netbox/tests/test_netbox_filtered_references.py:200-252`; `infrahub_sync/plan/problems.py:82-88, 430-451`).
- **`netbox.mdx`, "Limits", full read.** Every plan and sync reads every record, because the service requests a full extraction (`infrahub_sync/service/flow.py:520`).
- **`netbox.mdx`, "Requirements", install command.** The tag `netbox/v1.0.1` is not published yet; an MDX comment marks it.
- **`netbox.mdx`, "Troubleshooting".** Each row maps a validation finding or a run failure type to its cause (`validation.py:65-76, 255-340`; `infrahub_sync/service/failure_cause.py:199-200, 252-270`).
- **`netbox.mdx`, "A token with write enabled turned off is enough".** Reasoned from the NetBox REST API docs and the adapter's read-only calls; not tested against a running NetBox.

### Open questions for the reviewer or SME

- [ ] **Tag of the adapter version.** Confirm the tag name of NetBox adapter 1.0.1 in `opsmill/infrahub-sync-adapters` (TODO comment in "Requirements").
- [ ] **v1 tokens and NetBox 5.0.** Whether v1 tokens keep working is not known. The adapter maintainer can confirm before the page mentions them (TODO comment).
- [ ] **NetBox 4.7 interfaces.** An interface returns a count of IP addresses, not the list that the example's `ip_addresses` mapping reads (`test_netbox_benchmark_changes.py:66-70`). Should the page or the example cover it? (TODO comment)
- [ ] **Misspelled endpoint.** Which failure type does a run record when NetBox answers 404 for an endpoint such as `dcim.site`? Not tested (TODO comment).

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files`), with no broken link or anchor reported.
- Lint: rumdl reports no issues. Vale reports 0 errors and 1 warning (`Infrahub.simple-easy` on "simple mapping", which quotes the adapter's error message, `adapter.py:158`). The manual word check finds only that quotation.
- Step 9 audit passes: factual, placement, customer data, voice failure modes, terminology, corrections ledger, overview page content, thin input.
- Subject walk: 91 entries for 73 sentences and 12 table rows, 15 rewritten. Verb walk: 45 verbs listed, 5 replaced. Both in `dev/specs/docs/integrations-netbox.checks.md`.
- Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, decision-rules, overview-page-content, single-page-merge, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, step-5-sidebar, step-6-build-verify, step-7-redirects, step-8-cross-reference, audit-rigor, spec-drift, step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push.

## Impact & rollout

- **Backward compatibility:** no URL changed. `/adapters/netbox` still redirects to `/integrations/netbox`.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
