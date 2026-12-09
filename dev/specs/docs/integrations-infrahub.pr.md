# docs: rewrite the Infrahub adapter page

## Why

The Infrahub adapter page opened with a configuration instruction and a product description, kept a section for running the
adapter outside the service, which 3.0 does not support, and listed about 20 Infrahub SDK variables in one paragraph. A reader who
writes the destination block of a sync configuration could not tell from the start which account and token to create, which
permissions to grant, or what a sync records on the values it writes.

After this change the page follows the adapter template of the 3.0 documentation plan: what the adapter does, direction,
requirements, the stored credential, an example, settings, where each value came from, permissions, what the adapter writes, an
example mapping, limits and troubleshooting.

Pattern: one reference page with short how-to sections. The path and the sidebar entry do not change.

Out of scope (deferred):

- The rules that apply to every mapping and the loading of a schema stay on their current pages
  (`reference/schema-mapping.mdx`, `integrations/overview.mdx#load-an-example-schema-into-infrahub`,
  `automated-syncs/orchestration.mdx#branch-review`). The page links to them with a TODO comment to relink when the planned pages
  "Map fields, identifiers and relationships", "Prepare the Infrahub schema" and "Review changes in a Proposed Change" exist.
- The list of Infrahub SDK variables that the worker still reads is removed from this page; it belongs on the planned "Service
  settings" reference page.
- The description of plan files (`last_changes.jsonl` checks) and of the incremental read is removed: the service does not use
  incremental extraction (`docs/docs/reference/incremental-extraction.mdx` lines 14–26).

## What changed

**Sidebar placement:** Integrations > Infrahub adapter (unchanged).

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/integrations/infrahub.mdx` | Reference with short how-to sections | What the Infrahub adapter reads and writes, its credential, settings, lineage settings, permissions, limits and troubleshooting |

Section by section, against the previous page:

- **Opening** (new): what the adapter connects and when to read the page. Replaces "Use this adapter" and "What is Infrahub?".
- **Direction**: source and destination (`infrahub_sync/adapters/infrahub.adapter.json`). No sentence says Infrahub is the only
  possible destination.
- **Requirements**: nothing to install; `adapter-name-reserved` (`infrahub_sync/cli_adapters.py` lines 92–94).
- **The stored credential**: one field, `token` (`infrahub.adapter.json`), and one Infrahub account for each sync.
- **Example sync configuration**: the NetBox example's destination block (`examples/netbox_to_infrahub/package.yml` lines 42–46).
- **Settings**: table, then branch, page size and parallel reads, and connection. `parallel_read_kinds` is described as deprecated
  with no effect (`infrahub_sync/configuration/capabilities.py` lines 162–172). New: `undeclared-setting` and
  `inline-credential-value` (`infrahub_sync/configuration/validation.py` lines 264–305).
- **Where each value came from**: kept; the output example of `runs plan --detail` and the plan-file details removed.
- **Permissions of the Infrahub account**: kept as a table with two columns.
- **What the adapter writes** (new): create and update as one upsert, never delete (`infrahub.py` lines 1947–2002).
- **Example mapping, Limits, Troubleshooting**: kept and shortened; "Relationship handling" moved to the schema mapping reference link.
- **Removed**: "Direct adapter use", the paragraph of SDK variables, the version numbers of the tested Infrahub (see open questions).

No URL changed. No other page linked to an anchor of this page.

## How to review

### What needs reviewer attention

- **`docs/docs/integrations/infrahub.mdx` lines 5–7: opening.** Reasoned from the plan's reader and situation for adapter pages; no
  source states the situation for this adapter.
- **Lines 13–18: Direction.** Written so that it stays true when Peering Manager becomes a destination.
- **Line 36: one account for each sync.** From the previous page and `infrahub.py` lines 1142–1143.
- **Lines 158–166: Protection.** The previous page's statement about the Infrahub web interface is replaced by a link to the
  Infrahub documentation, because the two disagree.
- **Lines 199–203: What the adapter writes.** New section.

### Open questions for the reviewer or SME

- [ ] **Tested Infrahub version.** The previous page said 1.11.9; `deploy/install/platforms-and-limits.mdx` line 30 says 1.10.6.
  The page states no version (three TODO comments). Please confirm which one.
- [ ] **Protected values in the Infrahub web interface.** The previous page said the 1.10.6 web interface disables the edit field
  for accounts other than the owner; the current Infrahub documentation (`objects/metadata.mdx`, "Protected fields") says the edit
  form does not read the flag. Please confirm which versions behave which way.
- [ ] **Infrahub as a source.** What does the `mapping` key of a `schema_mapping` entry do when Infrahub is the source, and must the
  source and destination kinds have the same name (`infrahub.py` lines 1339–1381)? No 3.0 example uses Infrahub as the source.
- [ ] **Parallel reads of source and destination.** Does a plan read the source and the destination at the same time? Not known.
- [ ] **Adapter location.** The page says nothing needs installing. A code comment (`infrahub_sync/service/adapter_bootstrap.py`
  lines 229–233) names a planned cut-over of the Infrahub adapter; the page changes when it moves.
- [ ] **Peering Manager as a destination.** When it ships, add one sentence and a link to the Direction section.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: `pnpm run build` passed (`[SUCCESS] Generated static files in "build".`), no broken links or anchors reported;
  `onBrokenLinks` is `throw`.
- Lint: `uv run rumdl check docs/docs/integrations/infrahub.mdx`: no issues. Vale (`vale docs/docs/integrations/infrahub.mdx`,
  repository `.vale.ini`): 0 errors, 0 warnings, 0 suggestions. Manual word check (`simple`, `simply`, `easy`, `easily`, `just`):
  no matches.
- Step 9 audit: factual (each claim re-checked against `infrahub.py`, `infrahub.adapter.json`, `capabilities.py`,
  `validation.py`, `schema_validation.py` and the previous page), placement, customer data, voice failure modes, terminology,
  corrections ledger, overview page content, thin input.
- Subject walk: 139 sentences listed, 16 rewritten. Verb walk: 41 verbs listed, 8 replaced. Both in
  `dev/specs/docs/integrations-infrahub.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`,
  `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`,
  `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`,
  `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`,
  `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/overview-page-content.md`,
  `03-patterns/single-page-merge.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`,
  `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`,
  `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`,
  `02-workflow/step-5-sidebar.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-7-redirects.md`,
  `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`,
  `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
- Steps skipped: Step 5 (no sidebar change), Step 7 (this repository has no redirects mechanism).

## Impact & rollout

- **Backward compatibility:** No URLs changed.

## Checklist

- [ ] Changelog: not needed, documentation-only change.
- [ ] I have reviewed AI generated content

🤖 Generated with [Claude Code](https://claude.com/claude-code)
