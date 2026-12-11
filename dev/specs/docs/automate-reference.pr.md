# Why

The Infrahub Sync 3.0 documentation has no page that shows how to start a sync from Python code or over HTTP, no single list of service settings, no list of validation messages that is separate from the internal storage reference, and no glossary. This change adds five pages: two how-to pages for the Automate section and three reference pages.

Pattern: five single pages, no hub. Plan: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).

Out of scope (deferred):

- Sidebar entries, removal of old content and redirects: made once at merge, because other pages of the 3.0 section change `docs/sidebars.ts` in parallel.
- Moving the storage and record parts of `reference/durable-product-records.mdx` and the source-install steps of `reference/sync-http-api.mdx` to the contributor documentation (plan lines 108 and 110).
- Helm values in the settings tables: the Helm chart is not merged (`docs/docs/deploy/install/kubernetes.mdx` lines 113 to 114).
- The terms of the glossary that the plan lists and that were not defined from a source (a TODO comment on the page lists them).

## What changed

**Sidebar placement (to add at merge):**

| File | Type | Sidebar entry it needs | Old pages it replaces | Covers |
| --- | --- | --- | --- | --- |
| `docs/docs/automate/python-client.mdx` | How-to | Category "Development resources" (the label in the skeleton, plan heading "Development resources"), before `automate/ai-agent` | None. `reference/python-api.mdx` stays as the method reference. | Start a sync from Python code, wait, read the plan, apply it with its checksum, retry with an idempotency key, handle the end of a wait. |
| `docs/docs/automate/http-api.mdx` | How-to | Same category, after `automate/python-client` and before `automate/ai-agent` | None removed. The task parts of `reference/sync-http-api.mdx` and the HTTP part of `deploy/install/compose-deployment.mdx` (lines 1298 to 1336) are copied; both pages stay. | The same sync over HTTP with `curl`: health, configuration, plan, verify, apply, idempotent retries, the one write for each sync. |
| `docs/docs/reference/service-settings.mdx` | Reference | Category "Reference", after `reference/cli` | None removed. It copies the setting tables of `deploy/install/compose-deployment.mdx`, `reference/sync-http-api.mdx`, `reference/durable-product-records.mdx` and `deploy/install/kubernetes.mdx`; those tables stay on their pages. | Every setting by group: default, accepted values, the container that reads it. |
| `docs/docs/reference/validation-messages.mdx` | Reference | Category "Reference", after `reference/service-settings` | `reference/durable-product-records.mdx` lines 47 to 130 (the finding codes) become this page. The rest of that page moves to the contributor documentation (plan line 110) and its removal and redirect are made at merge. | The 28 finding codes by check, and the refusals that come before any finding. |
| `docs/docs/reference/glossary.mdx` | Reference | Category "Reference", last entry | None. | 27 terms, their names in the web interface, the CLI and the HTTP API, and links. |

What stayed the same: no existing page was edited, moved or deleted.

## How to review

### What needs reviewer attention

- `docs/docs/automate/python-client.mdx:` the example that creates, waits for, reads and applies a plan. It is written from `infrahub_sync/client/client.py` signatures and the models in `infrahub_sync/client/models.py` and was not run against a service.
- `docs/docs/automate/http-api.mdx:` the `curl` examples use a private `curl` configuration file for the token (from `compose-deployment.mdx` lines 1309 to 1326) and a `$SYNC_URL` variable. The reference examples put the token in a header and use port 8000; the Compose file publishes 8001.
- `docs/docs/reference/service-settings.mdx`: defaults were copied from the Compose page and the HTTP API reference. Not every default was compared with the code.
- `docs/docs/reference/validation-messages.mdx`: the 28 codes and the four refusal reasons exist as strings in the code (`infrahub_sync/configuration/` and `service/config_routes.py`); severities and meanings were taken from `durable-product-records.mdx` and not re-derived from the code. The declared-content group has 13 codes (the plan says 12), and `omission-contradicts-mapping` is an `error`.
- `docs/docs/reference/glossary.mdx`: entries rest on excerpts of the vocabulary page (the page was read in part), on the HTTP API terms and on the web interface source.

### Open questions for the reviewer or SME

The page-level questions are in the Notion page of questions and in the TODO comments (17 in all):

- [ ] Python client (4): the situation to name; the client version to install for a service and the supported Python versions; whether the client and API are marked unstable in 3.0; how to build an idempotency key.
- [ ] HTTP API (3): the choice between the HTTP API and the Python client; whether the rule that every account can verify, apply, resume and cancel any run ships in 3.0 (pull request 466); whether HTTP error codes are a stable contract.
- [ ] Service settings (2): the Helm column when the chart ships; the default of `INFRAHUB_SYNC_API_URL` for the CLI.
- [ ] Validation messages (3): the fix to state for each code whose source gives none; the page for the `omissions` key and the `incremental` feature; the adapter that reports `unsafe-rest-request-endpoint`.
- [ ] Glossary (5): confirm the vocabulary decisions; "node" or "object"; entries for V2 names; the terms still to define; whether "Cadence" is a visible label.

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
```

Verification:

- Build: passed; the five pages are generated and the build reports no broken link or anchor. `docs/build` was deleted.
- Lint: rumdl reports no issues in the 5 pages. Vale reports 0 errors, 0 warnings and 0 suggestions in the 5 pages. Manual word check for `simple`, `simply`, `easy`, `easily` and `just`: one match, the URL `https://pypi.org/simple/`.
- Step 9 audit: factual, placement, customer data (grep for names and email forms: no match), voice failure modes, terminology, corrections ledger (no corrections), overview page content (not applicable), thin input (gaps are TODO comments).
- Subject walk: 28, 28, 19, 10 sentence groups and the glossary entries listed for the five pages; rewrites after the walks, counting subject and verb changes together: python client 2, HTTP API 3, validation messages 2, service settings 0, glossary 0. Verb walk: 14, 12, 9, 7 and 6 verbs listed. Both in `dev/specs/docs/<page>.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (first 120 lines), `01-principles/product-terminology.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-2.5-spec-review.md` (no recommendations document), `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (sidebar and redirects not changed), `03-patterns/*` (single pages).

## Impact & rollout

- **Backward compatibility:** No URLs changed. The old pages stay until the merge step removes them.
