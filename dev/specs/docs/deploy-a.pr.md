# Why

A team that installs Infrahub Sync had no page that compares Docker Compose and Kubernetes, no page that lists the settings to change before the installation holds real data, and no single page that says what an upgrade deletes. This change adds those three pages. The existing pages stay in place.

Pattern: single-page merge (configure, upgrade) and a section overview (choose an installation).

Out of scope (deferred):

- Sidebar entries, removal of the old text and redirects: done once at merge, because other branches change the same files.
- A comparison table for Kubernetes: waits for the Helm chart to be published (plan line 2745).
- The page "Service settings", "Check health" and "Back up and restore Infrahub Sync": they do not exist yet, so the new pages name them without a link.
- Settings that affect writes to destinations other than Infrahub, and adapter install settings: not known, not on the pages (see TODO comments and the open questions on the Notion page).
- Audit findings not covered: the Kubernetes deployment page says it has no web interface (line 764), which the web interface setting of the Sync image contradicts. Not changed, because the page is not part of this change.

## What changed

| File | Type | Covers |
| --- | --- | --- |
| `docs/docs/deploy/install/overview.mdx` | Overview | What every installation runs, what Docker Compose needs, Kubernetes as in progress, what neither installation includes |
| `docs/docs/deploy/install/configure.mdx` | How-to with tabs | The three required values, the internal passwords, the `admin` account, your own PostgreSQL and object storage, automatic resume, applying a change |
| `docs/docs/deploy/maintain/upgrade.mdx` | How-to with tabs | What an upgrade deletes, steps before an upgrade, choosing a release, running it, replacing the installation with a fresh one |

Sidebar entry needed, for each page:

- `deploy/install/overview`: category "Install & configure", first item, and the category's `link` (`{ type: 'doc', id: 'deploy/install/overview' }`).
- `deploy/install/configure`: category "Install & configure", after `deploy/install/kubernetes`.
- `deploy/maintain/upgrade`: category "Maintain & upgrade", before `deploy/maintain/v2-to-v3`.

Old text each page replaces, for removal and redirects at merge:

- `configure.mdx`: the settings text in `deploy/install/compose-deployment.mdx` lines 88-184, 283-324 and 481-548, and in `deploy/install/kubernetes.mdx` lines 327-400 and 493-572. The old pages keep their URLs.
- `upgrade.mdx`: `deploy/observe/day-2-operations.mdx` lines 71-133, `compose-deployment.mdx` lines 1587-1665 (the heading "Resetting this alpha to a fresh deployment" is linked from four pages), and `kubernetes.mdx` lines 630-730.
- `overview.mdx`: none. It is a new page.

TODO comments in the pages (14):

- `overview.mdx`: the situation behind the choice (reasoned, not sourced); the `amd64` testing fact from the capabilities page; whether Kubernetes is mentioned before the chart is published.
- `configure.mdx`: the path of "Service settings"; whether the Kubernetes tabs stay until the chart is published; a procedure for changed PostgreSQL passwords on Docker Compose; how to use your own PostgreSQL on Docker Compose; the link to "Check health".
- `upgrade.mdx`: whether the page covers the alpha; the situation (reasoned); the first release that needs a fresh installation; whether the Kubernetes tabs stay; the link to "Check health"; the link to "Back up and restore Infrahub Sync".

## How to review

### What needs reviewer attention

- **`overview.mdx` lines 1-5 and 9:** the opening and the reasoned situation. Sourced from plan line 2712; marked as a recommendation.
- **`configure.mdx`, section "Replace the internal passwords":** lists six variables, where the plan names three (plan line 2820). The list follows `compose-deployment.mdx` lines 133-140.
- **`configure.mdx`, Compose tab of "Replace the internal passwords":** states that no rotation procedure is tested (`day-2-operations.mdx` line 149).
- **`upgrade.mdx` lines 7-14:** the warning and the situation. The situation is reasoned from sources that this page does not link.
- **`upgrade.mdx`, Kubernetes tab of "Run the upgrade":** three behaviors of the bootstrap Job that the plan does not list (`kubernetes.mdx` lines 672-698).

Everything else is copied from the Compose, Kubernetes and day-2 pages with the wording changed, and the sources are in the outlines.

### Open questions for the reviewer or SME

- [ ] **Kubernetes before the chart is published** — the plan rule says overview pages describe only what is built. Mention it in one sentence, or not at all?
- [ ] **Kubernetes tabs** — keep them on the configure and upgrade pages until the chart is published, or remove them?
- [ ] **Alpha or first 3.0 release** — does the upgrade page cover the alpha?
- [ ] **First release that needs a fresh installation** — which one, and where do its notes say so?
- [ ] **Situation paragraphs** — confirm the reasoned situations on the overview and upgrade pages.
- [ ] **Docker Compose with your own PostgreSQL** — which roles and databases does the server need, and how does the reader leave out the bundled `postgres` service?
- [ ] **Path of "Service settings"** — where does the page live?

The questions that the outlines raised are on the Notion page `431228b83025818b8433e058f7561c5f`.

## How to test

```bash
cd docs && pnpm run build
```

Verification:

- Build: passed (`pnpm run build`, 3 new pages compiled, no broken links reported).
- rumdl: no issues in 3 files. Vale: 0 errors, 0 warnings, 0 suggestions in 3 files.
- Step 9 audit: factual (the claims were re-checked against the current Compose, Kubernetes and day-2 pages and against `infrahub_sync/service/settings.py` for the password length and the encryption key size), placement (files are at the paths of the outlines), customer data (no names, hostnames or addresses outside `example.com`), voice failure modes, terminology, corrections ledger (no corrections yet), overview page content, thin input.
- Subject walk: 151 sentences listed, 18 rewritten. Verb walk: 79 verbs listed, 8 replaced. Both in `dev/specs/docs/deploy-install-overview.checks.md`, `deploy-install-configure.checks.md` and `deploy-maintain-upgrade.checks.md`.
- Rules read: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `03-patterns/comparison-page.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`. Not read: `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`, `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md`, `02-workflow/step-11-lint-commit-push.md` (the sidebar and redirects are done at merge).

## Impact & rollout

- **Backward compatibility:** no URLs changed. The old pages stay in place.
