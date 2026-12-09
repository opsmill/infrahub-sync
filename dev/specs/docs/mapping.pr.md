# Why

A reader who has chosen an adapter could not find, in one place, how to prepare the Infrahub schema, map source records to nodes, register and validate a sync configuration, or update it. This change adds five pages to the Mapping section of the Infrahub Sync documentation. The pages follow the order of the work: prepare the schema, write the configuration (a separate page, not in this change), map the data, register and validate, update.

Pattern: one page per task in a section of several pages, with an overview page at the head of the section.

Out of scope (deferred):

- The old pages stay in place: `docs/docs/reference/schema-mapping.mdx`, `docs/docs/mapping/configuration-package.mdx`, `docs/docs/plan-and-apply/running-a-sync.mdx` and the schema passages of the adapter pages. They are removed or reduced at merge, when the sidebar and the redirects change.
- `docs/docs/mapping/write-a-configuration.mdx` still has the version 2 title "Create a sync project". It is outside this change.
- The pages "Map NetBox and Nautobot data", "Create, review and apply a plan", "Manage schedules", "Store source credentials" and "Recover a failed sync" do not exist yet. The new pages link the current equivalents, each marked with a TODO.
- Plan approval is removed (PR #471). No page names it.

## What changed

Sidebar placement: Mapping, in this order. The sidebar and `docusaurus.config.ts` are not edited in this change.

| File | Type | Sidebar entry | Replaces | Lines |
|---|---|---|---|---|
| `docs/docs/mapping/overview.mdx` | Overview of a section | Mapping, first, as the section's overview | none (new) | 45 |
| `docs/docs/mapping/prepare-the-schema.mdx` | How-to | Mapping, after the overview | the schema passages of the NetBox, Nautobot, IP Fabric, Peering Manager, Slurp'it, Microsoft Graph and Webex adapter pages, and `deploy/install/compose-deployment.mdx` lines 1040-1090 (copy only; those pages stay until the redirects are set) | 43 |
| `docs/docs/mapping/map-data.mdx` | How-to | Mapping, after "Write a sync configuration" | `reference/schema-mapping.mdx` lines 1-283 (the mapping keys), and the mapping paragraphs of `mapping/write-a-configuration.mdx` | 139 |
| `docs/docs/mapping/register-and-validate.mdx` | How-to with web interface and CLI tabs | Mapping, after the mapping page | `mapping/configuration-package.mdx` sections "Registration and versions", "Check a package before registering it", "Register a package from the web interface", "Validate a version"; `plan-and-apply/running-a-sync.mdx` "Register the package" and "Validate the registered version" | 124 |
| `docs/docs/mapping/update.mdx` | How-to with tabs | Mapping, last | none (new); the facts come from `running-a-sync.mdx` "Change a registered package" and `automated-syncs/orchestration.mdx` | 84 |

## How to review

### What needs reviewer attention

- **`mapping/overview.mdx`**: the section "Why each team writes its own mapping" comes from the Notion capabilities page and discovery briefs, not from the repository. The statement that version 3.0 has no code generation step is left out and replaced by a TODO.
- **`mapping/prepare-the-schema.mdx`**: the loading steps use `infrahubctl` with `INFRAHUB_ADDRESS` and `INFRAHUB_API_TOKEN`. The documentation owner has not chosen one loading method; a TODO says so.
- **`mapping/map-data.mdx`**: merges reference content into a task page. Review the section "Limits".
- **`mapping/register-and-validate.mdx`**: the web interface tab is written from the frontend source (`frontend/src/features/configurations/PackageReview.tsx`) and the existing page; the web interface was not run.
- **`mapping/update.mdx`**: the section "After a change of the Infrahub schema" states only what the code shows (`PlanSchemaChangedError`).

### Open questions for the reviewer or SME

- [ ] **Does each sync read the Infrahub schema when it starts?** (overview, update) Only the capabilities page and the roadmap say it. Please confirm and name the code.
- [ ] **Which account may run `configs check --branch`?** (register-and-validate) The configuration package page says Configuration Manager or administrator; the documentation plan says administrator.
- [ ] **Relationship removal when the source value is empty.** (map-data) `deploy/install/platforms-and-limits.mdx` line 49 and `deploy/install/compose-deployment.mdx` lines 1260-1261 disagree.
- [ ] **Static values dropped by four adapters.** (map-data) Is this fixed before 3.0?
- [ ] **INFP-654 (transform and enrich).** (overview, map-data) What does it add to the Jinja templates?
- [ ] **Other destinations.** (all pages) In which release and for which adapters can the destination be a system other than Infrahub?
- [ ] **Which `infrahubctl` loading method stays**, and where the example schemas will live after the examples are renamed. (prepare-the-schema)
- [ ] **Local adapters.** (register-and-validate) Does the Sync API name the reason when registration refuses a configuration that names a local adapter?
- [ ] **Neither check contacts the source system.** (register-and-validate) The page cited for this in the plan was not found at the same line.
- [ ] **The meaning of line 42 of the Schema mapping reference** ("Map Infrahub Email, URL, and Color attributes to string values in the source"). (map-data)

## TODO comments in the pages

- `overview.mdx`: 2
- `prepare-the-schema.mdx`: 2
- `map-data.mdx`: 6
- `register-and-validate.mdx`: 5
- `update.mdx`: 2

Total: 17 (see `grep -rn TODO docs/docs/mapping/`).

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
uv run rumdl check docs/docs/mapping/overview.mdx docs/docs/mapping/prepare-the-schema.mdx docs/docs/mapping/map-data.mdx docs/docs/mapping/register-and-validate.mdx docs/docs/mapping/update.mdx
```

Verification:

- Build: `pnpm run build` completed with `[SUCCESS] Generated static files`, no broken-link error. The new pages are not in the sidebar, so the build does not show them in navigation. The anchors `#common-patterns-for-netbox--infrahub` and `#common-patterns-for-nautobot--infrahub` were not checked by the build.
- Lint: rumdl reports no issues in the five pages. Vale reports 0 errors, 0 warnings and 0 suggestions in the five pages.
- Step 9 audit: factual (claims re-checked against `infrahub_sync/cli.py`, the frontend and the existing pages), placement, customer data, voice failure modes, terminology, corrections ledger, overview page content, thin input. Not repeated for the commands, which were not run.
- Subject walk and verb walk, in `dev/specs/docs/mapping-*.checks.md`: overview 32 sentences and 6 verbs, 0 rewritten; prepare-the-schema 35 and 4, 2 rewritten; map-data 79 and 9, 3 rewritten; register-and-validate 73 and 8, 2 rewritten; update 34 and 4, 2 rewritten.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `step-0.5-detect-repo.md`, `step-1-preflight.md`, `step-2-audit.md`, `step-2.7-content-audit.md`, `step-3-outline.md`, `step-4-create-files.md`, `step-6-build-verify.md`, `step-8-cross-reference.md`, `step-9-pre-pr-audit.md`, `step-10-pr-description.md`, `04-infrahub/domain-lifecycles.md`, `docs-navigation-map.md`, `01-principles/no-customer-pii.md`, `corrections-ledger.md`, `product-terminology.md`, `voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`, `audit-rigor.md`, `spec-drift.md`, `03-patterns/overview-page-content.md`. Not read: `step-5-sidebar.md`, `step-7-redirects.md` (sidebar and redirects are done once at merge), `step-11-lint-commit-push.md`, `step-2.5-spec-review.md`, `_checklist.md`.

## Impact and rollout

- **Backward compatibility:** no URL changes in this change. Redirects for the removed pages are set at merge.
