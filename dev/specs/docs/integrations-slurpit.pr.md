# docs: rewrite the Slurp'it adapter page

## Why

A reader who connects Slurp'it could not find on the adapter page which Slurp'it data the adapter reads, which plannings must exist in Slurp'it, which settings they write, what the adapter cannot do, or what to change when a sync fails. The page followed the V2 order, referred to environment variables it no longer listed, and said twice that a run loads the active version. After this change, the page follows the template that every 3.0 adapter page uses: what the adapter reads, direction, requirements, credential fields, an example sync configuration, settings, an example mapping, limits and troubleshooting.

Pattern: single page, same path and sidebar entry.

Out of scope (deferred):

- The declaration allows a `token` setting that `slurpit.api` does not accept (`infrahub-sync-adapter.json` lines 10–17 in `opsmill/infrahub-sync-adapters`; `slurpit/api.py` line 18 of `slurpit-sdk` 0.9.158). It goes to the backlog as a possible adapter bug; the page does not mention the setting.
- Loading the example schema stays on `overview.mdx` until the planned page "Prepare the Infrahub schema" exists.
- The guide "Build inventory from IP Fabric or Slurp'it" is planned and not linked until it exists.

## What changed

**Sidebar placement:** Integrations > Slurp'it adapter (unchanged, `docs/sidebars.ts` line 53).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/slurpit.mdx` | Reference, with short how-to sections | What the adapter reads, its direction, what to install and prepare, the credential field, an example sync configuration, settings, the mapping names, limits and troubleshooting |
| `.vale/styles/spelling-exceptions.txt` | Vale vocabulary | Adds `multicast`, which the page uses for the networks `filter_networks` leaves out |

Sections of the page:

- **Opening and "What the adapter reads"**: devices, sites and planning results, read in full on each sync (`adapter.py` lines 27 and 221–254; `incremental_extraction: false`, declaration line 25), with a table of Slurp'it data to the Infrahub kinds of the example (`examples/slurpit_to_infrahub/package.yml` lines 43–210).
- **Direction**: version 1.0.1 declares the source role only; registration refuses a destination with `adapter-role-mismatch` (`infrahub_sync/configuration/validation.py` lines 464–473).
- **Requirements**: record the adapter source, install the adapter, let workers reach a package index for `slurpit-sdk` and `python-toon`, the Slurp'it address and API key, the plannings the mapping reads (`adapter.py` lines 172 and 249), and an Infrahub schema. No custom image (`managing-adapters.mdx` lines 248–256 and 333–375; `git-runtime.md` lines 39–58).
- **Credential**: one field, `token`, passed to the SDK as its API key (declaration lines 15–24; `credentials.mdx` line 92).
- **Settings**: `url` and `verify_ssl` (default `true`), the 30-second request limit of the SDK (`adapter.py` lines 89–91; `validation.py` lines 284–349; `slurpit/apis/baseapi.py` line 14).
- **Example mapping**: every mapping name the adapter accepts, and the `InfraDevice` entry of the example (`adapter.py` lines 121–254; `package.yml` lines 91–110).
- **Limits**: the order of prefixes and addresses, records left out for a missing peer, `static` values `false`, `0` and `""`, list attributes, deletes never applied, the device read at the start of each sync, and the unchecked private certificate authority (`adapter.py` lines 93–97, 172–209, 272, 278–310; `running-a-sync.mdx` lines 341 and 371–372; `private-ca.mdx` lines 35–38).
- **Troubleshooting**: nine rows, from registration findings to the messages the adapter raises (`validation.py`; `managing-adapters.mdx` lines 430–459; `adapter.py` lines 96, 226 and 242).

Removed: the vendor description of Slurp'it, the environment-variable sentence, the V2 `config.yml` explanation, the `vale off` block, and the repeated sentence about the active version.

## How to review

### What needs reviewer attention

- **`slurpit.mdx`, "Requirements"**: the install commands use the adapter source name `opsmill` and the tag `v1.0.1`. The tag is not published yet; an MDX comment marks it.
- **`slurpit.mdx`, "Example mapping" table**: the descriptions of `filter_networks` and `filter_interfaces` are written from `adapter.py` lines 133–219.
- **`slurpit.mdx`, "Limits"**: the first item (addresses get their prefix only when `filter_networks` loads first) is written from `adapter.py` lines 172–209 and was not tested against a Slurp'it server.

### Open questions for the reviewer or SME

- [ ] **Tag of the adapter version**: which tag does `opsmill/infrahub-sync-adapters` publish for `slurpitsync` 1.0.1? The page writes `v1.0.1`.
- [ ] **Planning slugs and columns**: are `routing-table`, `interfaces`, `hardware-info`, `software-versions` and `vlans`, and the columns `Interface`, `MAC_normalized`, `Vrf`, `Network`, `Mask` and `IP`, the same in every Slurp'it installation? The adapter hard-codes some of them (`adapter.py` lines 149–150, 172, 190 and 249). The Nautobot SSoT and NetBox plugin docs for Slurp'it do not say. Adapter owner, please confirm.
- [ ] **Where adapter messages appear**: how do `Unable to connect to Slurpit API`, `No planning found for name` and `Unsupported Slurp'it SDK mapping` appear in `infrahub-sync runs show` and on a sync's page?
- [ ] **Private certificate authority**: does the Slurp'it SDK trust `INFRAHUB_SYNC_CA_CERTIFICATES`? It builds `httpx.AsyncClient(verify=...)` (`slurpit/apis/baseapi.py` line 14).
- [ ] **Example link**: which Git reference should the link to `package.yml` use at release? The page links `feature/v3-develop`.
- [ ] **`static` values**: `schema-mapping.mdx` line 97 calls dropping `false`, `0` and `""` a known bug. Fixed before the release, or kept as a limit?

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files`), with `onBrokenLinks: 'throw'`.
- Lint: `uv run rumdl check docs/docs/integrations/slurpit.mdx`: no issues. `vale docs/docs/integrations/slurpit.mdx` (Vale at `/opt/homebrew/bin/vale`, repository `.vale.ini`): 0 errors, 0 warnings, after adding `multicast` to the spelling exceptions. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`): no match. `uv run invoke docs.lint` did not run: the worktree environment has no `dev` extra, so `invoke` cannot import the task modules; rumdl and Vale were run directly.
- Step 9 audit: factual pass against `adapter.py`, the declaration, `validation.py` and the linked pages; placement; customer data (no names, hostnames or addresses outside `example.com` and `localhost`); voice failure modes; terminology; corrections ledger (vocabulary rules of the plan); overview content; thin input.
- Subject walk: 50 sentences listed, 0 rewritten. Verb walk: 25 verbs listed, 2 replaced while drafting. Both in `dev/specs/docs/integrations-slurpit.checks.md`.
- Comparable docs read: Nautobot SSoT Slurpit integration (user and setup pages); Slurp'it's NetBox plugin README and its guides on slurpit.io.
- Rules read: gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.5-spec-review, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, decision-rules, overview-page-content, single-page-merge, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, step-5-sidebar, step-6-build-verify, step-7-redirects, step-8-cross-reference, audit-rigor, spec-drift, step-9-pre-pr-audit, step-10-pr-description, step-11-lint-commit-push.

## Impact & rollout

- **Backward compatibility:** no URL changed. No page links to an anchor of this page.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
