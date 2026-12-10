# Outline: Choose Docker Compose or Kubernetes (revision, 10 December 2026)

- Page: `docs/docs/deploy/install/overview.mdx`. Plan entry: plan.txt lines 2706-2746 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
- Kind of work: reorganizing and correcting an existing page (smaller update column of the required reads, plus the comparison-page rule). The earlier outline was written before the Compose and Kubernetes pages were folded into `get-started/install.mdx`; this file replaces it.
- Questions 1 to 3 of the earlier outline are already in the Notion open-questions page (lines for "Choose Docker Compose or Kubernetes"); not re-asked.

## Decision

- Scope: keep the page path and the anchors `#minimum-sync-version` (linked from `deploy/maintain/upgrade.mdx`) and `#stored-credentials-and-the-chart` (linked from `get-started/install.mdx`). Keep the Kubernetes release reference on this page, because those pages link to it.
- Change: add the comparison table the plan asks for, with both columns, because `get-started/install.mdx` and `platforms-and-limits.mdx` already describe Kubernetes. The plan rule "overview pages describe only what is built" is kept as a TODO for the product owner.
- Corrections found in code: the old text said all services run the Sync image (PostgreSQL and the object store do not: `docker-compose.yml`, chart `values.yaml`); "no release contains" the bootstrap record, start check and `tini` is false since 3.0.0a6 (`git show 3.0.0a6:infrahub_sync/service/start_check.py`, `development/Dockerfile`, GitHub release 26 November 2026); the resource table omitted the ServiceAccount (`templates/serviceaccount.yaml`, `values.yaml` 290-297).

## Sections and sources

| Section | Facts | Source |
| --- | --- | --- |
| Opening | One image, a set of services; Compose or Helm chart; when to choose each (reasoned, TODO) | `get-started/install.mdx` 8-25; plan 2712 |
| What every installation runs | Services, images, start-up job creates databases, roles, schema, bucket, work pool, Prefect deployment | `docker-compose.yml`; `install.mdx` 57-70, 111-115; chart `values.yaml` 93-165 |
| Compare the two installations | Table of six rows | `install.mdx` 32-44, 146-163, 283-293, 374-389; `platforms-and-limits.mdx` 8-30; chart README 30-45; `docker-compose.yml` 334; chart `values.yaml` 190-195 |
| What neither includes | No upgrade that keeps history, no backup, no in-place migration | `upgrade.mdx` 8-16, 208 |
| What a Kubernetes release contains | Resources, volumes, images | chart templates; `values.yaml` |
| Start order and the bootstrap record | Init containers, hashed Job, record, refusal line | chart `_helpers.tpl` 306-460, `bootstrap-job.yaml`; `start_check.py` 36-113; ADR 0045 |
| Minimum Sync version | First release with Prefect server, start check, tini, stored credentials: 3.0.0a6 | git tag 3.0.0a6; `gh release list`; chart README 30-40 |
| Stored credentials and the chart | Three variables | chart `api.yaml`, `worker.yaml`, `_helpers.tpl` 600-606; `settings.py` 73-76; `secrets.mdx` 28-40 |

## Not on this page

Install steps, settings, upgrade procedure, adapter installs: other pages.

## Gate summaries (written without waiting, per the brief)

- Gate 0: reorganizing and correcting an existing page. Missing material: why a team chooses one installation (already a question). Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, branch `docs/page-deploy-install-overview` from `origin/docs/v3-sidebar-sections`. One pull request, merged by the coordinator. Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.
- Gate 2: the page was read in full. Findings: false "all from the Sync image", stale "no release contains", missing ServiceAccount row, TODO about the amd64 fact now answered by `platforms-and-limits.mdx`, no comparison table, a Compose page link that was already correct. Inbound links: `upgrade.mdx:374`, `install.mdx:221`, `container-image.mdx:89`, and several pages that still link here as "Compose deployment". Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `03-patterns/overview-page-content.md`.
- Gate 2.7: comparable pages: Kubernetes object management and NetBox populating data, via `03-patterns/comparison-page.md` (not re-read online). Lifecycle: install, configure, upgrade, back up, reset, uninstall; the page covers install and states that upgrade and backup are not built. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `01-principles/product-terminology.md`.
- Gate 3: single page with one comparison table; placement per `04-infrahub/docs-navigation-map.md` (Deployment and management, Install and configure). Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `03-patterns/comparison-page.md`.
- Draft rules read: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `actors-and-causality.md`, `right-altitude.md`, `explain-and-describe.md`, `steps-vs-sections.md`, `failure-modes.md`, `checking-prose.md`.
- Gate 9: factual pass against code and chart (list above); placement unchanged; no customer data; terminology: "sync configuration" not used on this page except in the unchanged credentials paragraph; corrections ledger: none. Rules read: `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`.
- Not read, with the reason: `03-patterns/decision-rules.md`, hub-and-spokes files, `tutorial-shape-test.md` (single page, no hub or tutorial); `02-workflow/step-5-sidebar.md`, `step-7-redirects.md` (no sidebar or URL change in this task).
