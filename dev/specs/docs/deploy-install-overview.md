# Outline: Choose Docker Compose or Kubernetes

- Page: `docs/docs/deploy/install/overview.mdx` (new file). Plan entry: [plan.txt lines 2706-2746](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
- Kind of work: new feature docs (a new page). The existing facts come from `compose-deployment.mdx`, `kubernetes.mdx`, `container-image.mdx` and `platforms-and-limits.mdx` under `docs/docs/deploy/install/`.
- Page type: overview of a section that compares two installations. Proposed length: 40 to 70 lines, one comparison table, no commands, no settings.
- Branch: `docs/outline-section-deploy-a`. Pull request scope: one pull request for the whole section (to confirm with the user).

## Decision

- Scope: one new page, and one sidebar change. The category "Install & configure" has no link today (`docs/sidebars.ts` lines 92-102), so a reader who selects the category label opens nothing. The new page becomes the category's link (`link: { type: 'doc', id: 'deploy/install/overview' }`). The sidebar change belongs to the section skeleton and is not made here.
- Recommendation: build the table with the same rows for both installations, because Kubernetes gives each technique identical subsections so they can be compared (Step 2.7 benchmark, below). Kubernetes appears in one sentence marked as in progress until the Helm chart is published, then gets its own column. Reason: plan line 2745 and the plan rule that overview pages describe only what is built.
- Open: whether the Kubernetes installation is described at all before the chart is published (question 1).

## What the research changed

- Comparable docs read: Kubernetes object management and NetBox Populating Data, as cited in the comparison-page rule (`rules/03-patterns/comparison-page.md`); not re-read for this outline because the plan already names the model page, the Infrahub `deploy-manage/install-configure/install/overview.mdx`. The two ideas that carry over: every option gets the same beats, and options go from simplest to most automated.
- Adjacent mechanism the reader could confuse: running Infrahub Sync from a source checkout (`docs/docs/get-started/install.mdx` lines 17-30, "Two ways to run V3"). That page already settles it for readers who want the latest changes. This page links to it and does not repeat it. The plan puts source builds in the contributor documentation (plan line 2742).

## Section plan

Each line is a fact the page states, with its source. Paths are relative to `docs/docs/`.

### Opening (capability and situation, 3 to 5 lines)

- Infrahub Sync installs from one container image as a set of services, and a team chooses where that installation runs. Source: `deploy/install/container-image.mdx` lines 5-7 (current file; plan cites the same lines).
- Situation, labelled as a recommendation for the product owner to confirm: a team that runs Infrahub on Kubernetes wants Infrahub Sync in the same cluster; a team that evaluates Infrahub Sync wants to run it without a source checkout and without a Python environment on the host. Source: plan line 2712 (roadmap INFP-775 and INFP-692, capabilities page "Run Infrahub Sync as a production service"). The plan line also cites a customer call. That call is not read and is not named on the page (no-customer-pii rule).

### What every installation runs (one short paragraph, no table)

- The Sync API, one or more workers, a Prefect server, PostgreSQL and S3-compatible object storage, all from one image. People connect to the Sync API with the CLI or the web interface. Source: `deploy/install/compose-deployment.mdx` lines 8-14 and 53-62; `deploy/install/kubernetes.mdx` lines 5-10 and 22-32.
- On the first start, a start-up job creates the databases, the bucket and the group of workers before the Sync API starts. Source: `compose-deployment.mdx` lines 59 and 1603-1607; `kubernetes.mdx` lines 27 and 40-79.

### Comparison table (the two installations on the same rows)

| Row | Docker Compose | Kubernetes | Source |
| --- | --- | --- | --- |
| Where it runs | One server | One namespace of a cluster | `compose-deployment.mdx` lines 8-14; `kubernetes.mdx` lines 5-10 |
| What the host needs | Docker with Docker Compose 2.24 or later; Linux amd64 or arm64; no source checkout and no Python | Kubernetes 1.36 or 1.37, Helm 4.2.4, `kubectl` | `compose-deployment.mdx` lines 26-35; `kubernetes.mdx` lines 119-123 |
| Reaching the Sync API | Port 8001 on `127.0.0.1`; no public access and no TLS | An Ingress or the Gateway API, with TLS ending there; neither tested on a cluster | `compose-deployment.mdx` lines 36-38 and 1712-1715; `platforms-and-limits.mdx` lines 46-50 |
| What was tested | One host; only amd64 tested on a server with nothing else installed (capabilities page) | One Sync API and one worker; OpenShift not tested | `kubernetes.mdx` lines 766-769; plan line 2722 |
| Status | Built and published | In progress; the chart is not published | `kubernetes.mdx` lines 128-134; plan line 2751 |
| Steps | "Install Infrahub Sync" in Get started | "Install on Kubernetes" | plan lines 2719 and 2739-2740 |

- Kubernetes column: shown only when the chart is published (plan line 2745). Until then the table has one installation column and the sentence "A Helm chart for Kubernetes is in progress" below it. Source: plan line 2745; `kubernetes.mdx` lines 128-134.

### What neither installation includes today (3 bullets)

- An upgrade that keeps past syncs, a backup and restore procedure, and an in-place migration of stored records. Both installations keep data in a PostgreSQL volume and an object storage volume. Planned under INFP-663. Source: `compose-deployment.mdx` line 1716; `kubernetes.mdx` line 770; plan lines 2729-2732.
- The reader is told this applies to both, so it does not decide the choice.
- Links: "Upgrade Infrahub Sync" (what an upgrade deletes today).

### Where to go next (links)

- "Install Infrahub Sync" (Compose steps), "Install on Kubernetes", "Configure Infrahub Sync", "Supported platforms and limits", "Try Infrahub Sync with the NetBox demo".

## Not on this page

- Compose steps and the `.env` script, Kubernetes steps, each setting: other pages (plan lines 2738-2742).
- Running from a source checkout: contributor documentation.
- "Check the installation before it starts" (INFP-775): planned; mentioned only when built (plan line 2746).

## Corrections ledger (user corrections that apply)

- None yet in this session. The brief's rules apply: no jargon, "node" and "view" where they fit, no names of customers or people, they/them.

## Source mapping

| Section | Open these before drafting |
| --- | --- |
| Opening | `deploy/install/container-image.mdx` lines 1-10; plan lines 2710-2712 |
| What every installation runs | `compose-deployment.mdx` lines 8-14, 53-70; `kubernetes.mdx` lines 16-38 |
| Table | `compose-deployment.mdx` lines 24-38; `kubernetes.mdx` lines 117-134, 762-770; `platforms-and-limits.mdx` lines 40-50 |
| Neither includes | `compose-deployment.mdx` line 1716; `kubernetes.mdx` line 770; plan lines 2729-2732 |

## Gate summaries

Written without waiting for the user, as the brief directs. Each gate is one block.

### Gate 0: triage

- Kind of work: new feature docs (new page). The plan is an approved outline, so the route is Step 1, Step 2, Step 2.5, Step 2.7, Step 3.
- Missing material that matters: why a team would choose one installation over the other. The plan supplies a recommended situation (line 2712); it is marked as reasoned, not sourced. No other gap.
- Pull requests: one for the section, to confirm.
- Repository check: `opsmill/infrahub-sync`; docs in `docs/docs/`, Docusaurus sidebar in `docs/sidebars.ts`, default branch `main`, work branch `docs/v3-adapter-pages`. Redirects: not checked here; the page is new, so it needs none.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

### Gate 2: audit

- The page does not exist. The nearest existing material is `compose-deployment.mdx` (1,700+ lines, 90 KB), `kubernetes.mdx` and `platforms-and-limits.mdx`. None of them compares the two installations. The Compose page opens with its own prerequisites and links to Kubernetes in one line (line 22).
- Inconsistency: `kubernetes.mdx` line 764 says "It has no web interface". The Sync image serves the web interface when `INFRAHUB_SYNC_WEB_DIRECTORY` holds a built interface (`compose-deployment.mdx` line 182; `infrahub_sync/service/settings.py` lines 3 and 69). Whether the Kubernetes chart exposes it is not known (question 2).
- Inbound links: `compose-deployment.mdx` line 22 and 1713, `platforms-and-limits.mdx` lines 38-45, `get-started/install.mdx`. Step 8 acts on them later.
- Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `03-patterns/overview-page-content.md`.

### Gate 2.5: spec review

- Navigation map: Deployment & Management > Install & configure holds "Hardware reqs, Installation, Production deployment, Configure" (map lines 124-127), so the placement is right. The page is a concept (overview) in the map's quadrant table (map lines 183-186).
- Hub category without a link: "Install & configure" in `docs/sidebars.ts` has no `link`. Finding: add the link (see Decision).
- Satellite repo: Infrahub Sync is its own site; no cross-repo split.
- Rules read: `02-workflow/step-2.5-spec-review.md`, `04-infrahub/docs-navigation-map.md`.

### Gate 2.7: comparable docs and gaps

- Comparable class: data sync and ETL deployment (Airbyte, Meltano), and the Infrahub model page named in the plan. Not re-read here; the plan already lists what the model page covers (plan line 2709).
- Domain lifecycle: install, configure, upgrade, back up, reset, uninstall. The overview covers install only, and states that upgrade and backup do not keep history yet (lifecycle row built from `kubernetes.mdx` lines 630-770 and `compose-deployment.mdx` lines 1525-1716).
- Sourceable: every row of the table (sources above).
- Not sourceable, so asked: the situation in the opening (question 3); whether Kubernetes appears before the chart exists (question 1).
- Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `01-principles/product-terminology.md`.

### Gate 3: outline

- Pattern: single page with one comparison table. A hub is not needed, because the category's pages are separate how-to and reference pages.
- Rules read: `02-workflow/step-3-outline.md`, `03-patterns/comparison-page.md`.
- Rules not read, with the reason: `03-patterns/decision-rules.md`, `03-patterns/hub-and-spokes.md`, `03-patterns/hub-and-spoke-scope.md`, `01-principles/tutorial-shape-test.md` (the page is a single overview, not a hub or a tutorial; the new-feature column of the required reads was not applied in full for budget). All Draft and Ship rules: not read, because drafting is out of scope for this task.

## Open questions

1. The plan rule says overview pages describe only what is built, and the Kubernetes chart is not published ([plan line 2745](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93); `kubernetes.mdx` lines 128-134). Does the page mention Kubernetes in one sentence now, or not at all?
2. `kubernetes.mdx` line 764 says the deployment has no web interface, and the plan flags it (plan line 654). Does the chart serve the web interface from the Sync image? Not known from the sources read.
3. The situation in the opening is reasoned, not sourced (plan line 2712). Can the product owner confirm or correct it?
4. Should the overview say that the worker needs access to a package index to install adapters (`compose-deployment.mdx` lines 588-593)? The decision "pages do not mention adapter environment variables" covers the variables, not the network requirement. Not known.

## Gate summaries after drafting

### Gate 9: pre-PR audit

- Page: `docs/docs/deploy/install/overview.mdx`. Written at the path of this outline; the sidebar entry, removals and redirects are left for the merge.
- Factual pass: each claim was checked again against the current Compose, Kubernetes and day-2 pages, and the password length and encryption key size against `infrahub_sync/service/settings.py` lines 76-91. The Kubernetes sentence uses the plan wording (in progress) and carries a TODO.
- Placement pass: path and section match this outline and the navigation map (Deployment & Management).
- Customer-data pass: no customer or personal names; example host `s3.example.com` only. The plan line that cites a customer call is not carried onto the page.
- Voice, terminology and naturalness passes: counts and path in `overview` checks file named in `deploy-a.pr.md`. Corrections ledger: no corrections made in this session.
- Thin-input tell: the situation paragraphs are reasoned and marked with TODO comments.
- Build passed, rumdl and Vale clean (3 pages).
- Rules read: the Draft, Build and Ship rows of the required reads (listed in `deploy-a.pr.md`).

### Gate 10: PR description

- Written once for the group at `dev/specs/docs/deploy-a.pr.md`.
