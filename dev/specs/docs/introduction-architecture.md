# Outline: Architecture

Page: `docs/docs/introduction/architecture.mdx` (new file). Page type: concept page, single page.
Plan entry: [Infrahub Sync 3.0 documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93), plan.txt lines 606-658.
Repository state read: branch `docs/v3-adapter-pages` at `24b945dac`.

## Decision

- Kind of work: new feature docs. The page replaces the "Service components" paragraph of `docs/docs/readme.mdx` (lines 100-105) and has no other existing source page; the best source is `dev/knowledge/sync-architecture.md` (developer knowledge, not reader documentation).
- Scope asked for: the seven statements of the plan entry. Scope this outline proposes: the seven, corrected, plus one short section on adapters (see "What the research changed", item 1). The reader question of the page, which container opens connections to which system, cannot be answered correctly without it.
- Left out on purpose: settings of each service, trusting a certificate authority, TLS, protecting credentials, backups (plan line 651). The page links them when they exist.
- Pull request scope: not decided here (outline run only).

## What the research changed

1. Adapters are missing from the plan. The Sync image carries no adapter except the Infrahub adapter. An Adapter Manager or an administrator installs every other adapter from an HTTPS Git repository. The Sync API reads the Git repository during the install request and stores the files in the product database. Each worker installs the version from that stored source and never reaches the Git server, but it reaches the package indexes (`docs/docs/integrations/managing-adapters.mdx:5-12`; `docs/docs/deploy/install/compose-deployment.mdx:588-600`, `671-690`). Three network facts follow, and the page is about network access: the Sync API reaches the Git server and the package indexes; the worker reaches the package indexes; the worker keeps installed versions on a volume (`docker-compose.yml:26-28`, `compose-deployment.mdx:588-606`). Recommendation: add one short section. The user decides (see question 1).
2. Plan statement 5 says "the worker connects to the source system and to Infrahub. The CLI does not." This is incomplete. The Sync API also reads the destination: `configs validate --branch` "reads that branch" with the stored credential of the destination block (`docs/docs/plan-and-apply/running-a-sync.mdx:132-135`). The worker connects to the source system and the destination for every run stage. The Sync API connects to the destination for that validation, to the Git server for an adapter install, and to the package indexes. The page says so.
3. Plan statement 7 says Kubernetes is "planned for 3.0". A Kubernetes page exists in this branch (`docs/docs/deploy/install/kubernetes.mdx`): the `infrahub-sync` Helm chart in `opsmill/infrahub-helm` runs the same services. The page says the Helm chart exists and links it. The Kubernetes page limits are: one Sync API and one worker are the tested replica counts, no backup or restore (`kubernetes.mdx:758-770`, `deploy/install/platforms-and-limits.mdx:40-48`).
4. The web interface is not in the plan's list of parts. The Sync API port serves the web interface at its root and the Sync API under `/api`, with no other port, service or setting (`compose-deployment.mdx:829-834`, `762-770`). The Kubernetes page says the Kubernetes deployment "has no web interface" (`kubernetes.mdx:764`, tracked in issue 421). The two statements are about different installations, so the page states the web interface for Docker Compose only, and question 2 asks whether the same image serves it on Kubernetes.
5. The plan says PostgreSQL stores "sync configurations, runs and results" and object storage stores "plans and the files a sync needs to resume". The sources say: PostgreSQL holds the product database and the Prefect database, as two databases; the object store holds plans and artifacts, and internal plan checkpoints (`compose-deployment.mdx:55-58`; `dev/knowledge/sync-architecture.md:22-24`, `61-63`). The page uses these words. The object store in the Compose file is Silo, a maintained build of the MinIO server under AGPLv3 (`compose-deployment.mdx:72-84`); `dev/knowledge/sync-architecture.md:24` says MinIO and is out of date. The reader page says "S3-compatible object storage" and does not name the product; the Compose page has the licence note.
6. Certificates: plan statement 5 says a private certificate authority "must be trusted by the worker, not by the computer where the CLI is installed". The facts: the CLI host trusts the CA of the Sync API address only (`docs/docs/deploy/install/private-ca.mdx:6-8`); `sync-bootstrap`, `sync-api` and `sync-worker` each trust the directory named in `INFRAHUB_SYNC_CA_CERTIFICATES` (`compose-deployment.mdx:550-562`). The page says the worker and the Sync API trust it, and the CLI computer trusts only the Sync API's own certificate. It links the page instead of describing the setting.
7. `readme.mdx:104-105` says a Compose worker cannot trust a custom certificate authority yet. This contradicts items 6 and `compose-deployment.mdx:550-585`. The readme is replaced by the new Introduction pages; the correction goes into the readme rewrite, not into this page.
8. Prefect: the plan says "The Docker Compose installation publishes no Prefect port" (plan line 624). Confirmed: the Compose file publishes only the Sync API port (`docker-compose.yml:333-334`; `compose-deployment.mdx:762-770`). Prefect's UI is off by default and a support-session override turns it on (`compose-deployment.mdx:886-935`). `running-a-sync.mdx:601-621` explains how to find a run's Prefect flow runs. Neither is placed by the plan (plan line 657). See question 3.

## Reader and the situation

- Reader: a platform engineer who installs and operates Infrahub Sync, or a network engineer who must open network access or trust a certificate authority for it. Recommendation in the plan (plan line 610), based on the messaging brief's Platform Engineer persona (not opened).
- Question: which services make up Infrahub Sync, where does it store its data, and which service connects to which system?
- Situation: before installing, the reader needs to know which container opens connections to the source system and to Infrahub. A source address of `localhost` in a configuration means the worker container itself. Sources: `docs/docs/get-started/netbox-to-existing-infrahub.mdx:207-210` (the line says `localhost` and `127.0.0.1` inside the worker refer to that container); `docs/docs/deploy/install/private-ca.mdx:6-8`. The production-operation sentences of the plan's situation (months of operation, backup, secure access, audit) cite Notion pages not opened; this outline keeps only what the repository sources support.

## Pattern and placement

- Pattern: single concept page. Model page: `overview/architecture.mdx` in the Infrahub documentation (plan line 609; "Component deep dive", one section per service). Take only that shape; the plan sets 60 to 100 lines.
- Placement: Introduction, per the plan and the navigation map ("Introduction: Architecture, concept pages, each a single page").
- Length: 60 to 100 lines, one diagram, no settings tables, no commands.

## Section by section

### Opening (no heading)

- States: Infrahub Sync runs as a set of services from one container image: the Sync API, the worker, the bootstrap job and the CLI come from the same image, as does the Prefect server. PostgreSQL and S3-compatible object storage are the only parts that keep data. Sources: `docker-compose.yml:184`, `241-242`, `260-262`, `346-347`, `451-452` (same image on each service); `compose-deployment.mdx:8-14`; `docker-compose.yml:21-29` (only PostgreSQL and the object store keep data, plus the adapter volume).
- Flag: the plan says the image "contains the Sync API, the worker, the bootstrap job and the CLI". The Compose file runs the CLI as a profile `cli` service on demand (`compose-deployment.mdx:52-62`). The page says it as the file does.

### The parts (diagram, then one short section each)

Diagram adapted from `dev/knowledge/sync-architecture.md:26-42`, with three additions: the web interface as a client of the Sync API, the worker's connections to the source system and to Infrahub, and the Sync API's connections to the Git server and the package indexes during an adapter install.

```text
web interface / CLI / Python client --> Sync API ---> PostgreSQL (product + Prefect databases)
                                          |   \--> object storage (plans, artifacts)
                                          |   \--> Infrahub (configs validate --branch)
                                          |   \--> Git server, package indexes (adapter install)
                                          v
                                    Prefect server <--- worker --> source system
                                                           |  \--> Infrahub (read schema and nodes, write)
                                                           \-----> PostgreSQL, object storage, Sync API (credentials)
```

Sections, each one short (what it does, what it connects to), in this order:

1. Sync API. Accepts configuration packages and run requests, serves plans and results, serves the web interface at its root, publishes the one port, `8001` on `127.0.0.1` by default, over plain HTTP. Sources: `dev/knowledge/sync-architecture.md:20`; `compose-deployment.mdx:762-770`, `829-834`, `1710-1716`; `docker-compose.yml:333-334`.
2. Worker. Polls the Prefect work pool, runs each stage as a process, connects to the source system and Infrahub, asks the Sync API for the values of the stored credentials a run names. Source: `dev/knowledge/sync-architecture.md:55-60`; `integrations/credentials.mdx:9-14`. Statement the page makes about addresses: an address that works from the reader's computer can fail from the worker container (`netbox-to-existing-infrahub.mdx:207-210`).
3. Prefect server. Schedules and records flow runs. It runs inside Infrahub Sync, serves no UI by default and publishes no port; direct Prefect submission is retired in 3.0 and refuses every request (`readme.mdx:88-90`; `dev/knowledge/repository-tour.md`, Execution routes table). Source for "not an interface for readers": plan line 627, open question 11 answered "removed". Flag: the plan quotes the Notion Architecture page for "internal integration"; this outline did not open it.
4. PostgreSQL and object storage. Stored data: configuration packages and versions, runs and results, accounts, schedules and encrypted credentials in the product database; Prefect's own records in the second database; plans, artifacts and plan checkpoints in object storage. Sources: `compose-deployment.mdx:55-58`; `dev/knowledge/sync-architecture.md:22-24`. Flag: "accounts, schedules and encrypted credentials" in the product database is not stated in one sentence in the sources read; the page says "product records" and lists only what a source names. See question 4.
5. Bootstrap job. Runs before the Sync API and worker start: prepares the databases, the object storage bucket, the Prefect work pool and the service deployment, and the schedules in Prefect; registers nothing; records the Sync version and work pool name last. The Sync API and the worker refuse to start when that record is missing or names another version or pool. Sources: `compose-deployment.mdx:748-760`; `infrahub_sync/service/bootstrap.py:1-20`.
6. Adapters (the section proposed in "What the research changed", item 1). Only if the user accepts it.
7. Installation methods. Docker Compose installs everything on one host, with no clustering, no ingress and no TLS (`compose-deployment.mdx:1710-1716`). The Helm chart in `opsmill/infrahub-helm` installs the same services on a Kubernetes cluster (`kubernetes.mdx:5-14`). Links to "Install Infrahub Sync" and the "Install and configure" overview (`docs/docs/get-started/install.mdx`). Backups: neither has backup or restore (`compose-deployment.mdx:1716`; `kubernetes.mdx:770`).

### Credentials (inside section 2 or its own short section)

- Credentials are stored encrypted. The Sync API gives the values only to the `worker` account, for a run in progress, and the worker uses them for that stage only. A worker needs no credential variable in its own environment. Sources: `docs/docs/integrations/credentials.mdx:9-14`, `59-69`, `286`.

### What the services do without the reader

- At each start the bootstrap job does the preparation of section 5. The worker compares each installed adapter directory with its manifest before each run that uses it (`compose-deployment.mdx:588-600`). Source for the plan's sentence: `compose-deployment.mdx:748-760`.

### Where to go next

- Links to "How Infrahub Sync works", "Install Infrahub Sync", and the install and operate pages that exist. Planned pages named in the plan (service settings, TLS, backups, protecting credentials) get no link until they exist.

## Mapping back to sources

| Section | Sources |
|---|---|
| Opening | `docker-compose.yml:21-29, 184, 241-262, 346-347, 451-452`; `compose-deployment.mdx:8-14, 52-62` |
| Sync API | `dev/knowledge/sync-architecture.md:20, 44-47`; `compose-deployment.mdx:762-770, 829-834` |
| Worker and credentials | `dev/knowledge/sync-architecture.md:55-60`; `integrations/credentials.mdx:9-14, 59-69, 286`; `get-started/netbox-to-existing-infrahub.mdx:207-210`; `plan-and-apply/running-a-sync.mdx:132-135` |
| Prefect | `readme.mdx:88-90`; `compose-deployment.mdx:886-935`; `dev/knowledge/repository-tour.md` (Execution routes) |
| Storage | `compose-deployment.mdx:55-58, 72-84`; `dev/knowledge/sync-architecture.md:22-24, 61-63` |
| Bootstrap | `compose-deployment.mdx:748-760`; `infrahub_sync/service/bootstrap.py:1-20` |
| Adapters | `integrations/managing-adapters.mdx:5-12`; `compose-deployment.mdx:588-600, 671-690` |
| Installation | `compose-deployment.mdx:1710-1716`; `kubernetes.mdx:5-14, 758-770`; `deploy/install/platforms-and-limits.mdx:40-48` |

## Open questions (also appended to the Notion page)

1. Adapters on this page: should the page carry a short section on adapters, because the Sync API reaches the Git server and the package indexes and the worker reaches the package indexes? Without it, the page answers "which container connects to which system" incompletely.
2. Web interface on Kubernetes: `kubernetes.mdx:764` says the Kubernetes deployment has no web interface (issue 421), while the Sync API serves it at its root on Compose (`compose-deployment.mdx:829-834`). Do both use the same image with the web interface included, or does the chart exclude it?
3. Prefect pages: where do the "Open the Prefect UI" procedure (`compose-deployment.mdx:886-935`) and "Find a run's flow runs in Prefect" (`running-a-sync.mdx:601-621`) move? The plan names no destination (plan line 657).
4. Data in PostgreSQL: may the page list accounts, schedules and encrypted credentials as product records in the product database? The sources read name configurations, runs and results only (`compose-deployment.mdx:55-58`).
5. Prefect wording: the plan quotes the Architecture page of the plan for "an internal integration, not a second supported product interface" (plan line 627). That page was not opened; confirm the sentence.

## Gate summaries

### Triage

- Kind of work: new feature docs. Have: approved plan entry, the Compose file and page, the Kubernetes page, the code. Missing: the Notion capabilities page, messaging brief and Architecture page were not opened (token budget).
- Route: 1, 2, 2.5, 2.7, 3. Pull requests: not decided here.
- Rules read since the start: the same fifteen files listed in the triage summary of `dev/specs/docs/introduction-how-it-works.md`; the files not read and their reasons are listed there.

### Audit of existing content

- Sources read: `readme.mdx:92-120` (the service component bullets), `dev/knowledge/sync-architecture.md:1-230`, the Compose file, the Compose, Kubernetes and platform pages (selected ranges).
- Inconsistencies reported, not fixed: `readme.mdx:104-105` (certificate authority); `kubernetes.mdx:764` (web interface); `dev/knowledge/sync-architecture.md:24` (MinIO, now Silo); `readme.mdx:84` lists direct Prefect deployment (plan line 656).
- Inbound links: none to an architecture page yet.
- Rules read: none new.

### Comparable docs and gap list

- Comparable products: not read for this outline; the plan names the Infrahub architecture page as the model. Statement: the comparison step was not done.
- Sourced and proposed: items 1 to 8 under "What the research changed".
- Not sourceable: questions 1 to 5.
- Rules read: none new.

### Outline

- Placement: Introduction, per the navigation map. Pattern: single page. Why-layer: situation stated from repository sources only. Tutorial verdict: not applicable.
- Rules read: none new.

## Round 2 (branch `docs/page-introduction-architecture`)

Changes after checking every statement against the Compose file, `bootstrap.py`, `start_check.py`, `orchestration/flow.py` and the install, adapters, private CA and configure pages:

- Adapters section stays (question 1 settled in the page). The diagram shows the Git server and the package indexes.
- Two bootstrap jobs, not one: `db-bootstrap` creates the databases and roles; `sync-bootstrap` prepares the product schema, bucket, work pool, service deployment and Prefect schedules, then writes the record.
- The Compose file can leave out its object store and use your own S3-compatible store (`configure.mdx`).
- Vocabulary: "sync", not "run", for the thing a person starts; "Infrahub Sync image", not "Sync image".
- Links repaired (install pages merged into `deploy/install/overview.mdx`; `credentials.mdx` is "Store source credentials"; first-sync page).
- Kept TODOs: Kubernetes web interface (question 2), Prefect wording and placement (questions 3 and 5), product database records (question 4).
- Walks: `introduction-architecture.checks.md` holds the subject walk (50 sentences, 3 rewritten) and the verb walk (14 listed, 1 replaced).

## Gate summaries, round 2

### Triage (Step 0, 0.5, 1)

- Kind of work: an update to an existing page (a revision of a page written in round 1). Route: 1, 2, 2.7, 3. One pull request, made by the coordinator. Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, base `docs/v3-sidebar-sections`, local branch `docs/page-introduction-architecture`.
- Rules read since the start: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`.

### Audit (Step 2) and content audit (Step 2.7)

- Page read in full (49 sentences). Found: stale link targets, one bootstrap job described where there are two, the object store described without the option to use your own, "run" used for a sync, a page named as the subject of "describes".
- Comparable docs: the plan names the Infrahub architecture page as the model; not re-read in this round (the benchmark of round 1 stands).
- Code accuracy pass: Compose file (services, ports, volumes, tmpfs), `bootstrap.py`, `start_check.py`, `worker.py`, `orchestration/flow.py`, the web interface and TLS statements in `install.mdx`.
- Domain lifecycle: install, start, bootstrap, run, upgrade, backup. Upgrade and backup are on the Compose and Kubernetes pages, not here (plan line 651).
- Rules read since the last gate: `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-2.5-spec-review.md`.

### Outline (Step 3)

- Placement: Introduction, concept page, single page (`04-infrahub/docs-navigation-map.md`, "Introduction ... each a single page"). Pattern: single page (`03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`). Scope: unchanged from round 1 plus the fixes above. Pull request scope: one.
- Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md` (lines 1 to 150), `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`, `dev/guidelines/documentation-vocabulary.md`.

### Draft (Step 4) and audit (Steps 9, 10)

- Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
- Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (no sidebar or URL change); `03-patterns/hub-and-spokes.md`, `tutorial-extraction.md`, `tutorial-shape-test.md`, `comparison-page.md` (not the pattern of this page); `04-infrahub/docs-navigation-map.md` lines 150 to the end (reference and project sections).
- Step 11 push and pull request: skipped, the coordinator merges.
