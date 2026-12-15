# Outline: Upgrade Infrahub Sync

- Page: `docs/docs/deploy/maintain/upgrade.mdx`. Plan entry: plan.txt lines 3105-3159 ([documentation plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
- Kind of work: reorganizing existing docs (the page holds merged text from the earlier day-2, Compose and Kubernetes pages, and the merge left the old text below the new text). Page type: how-to with a Docker Compose tab and a Kubernetes tab.
- Branch: `docs/page-deploy-maintain-upgrade` (local, from `origin/docs/v3-sidebar-sections`). One pull request for the section (the coordinator merges).
- Placement per the navigation map: Deployment & Management, "Maintain & upgrade" (`deploy/maintain/`). Matches the sidebar (`docs/sidebars.ts` line 136).

## Gate summary: triage (Step 0)

- Kind of work: reorganizing existing docs. The page of 495 lines holds two layers: a new draft (lines 1-210) that follows the plan, and the old merged text (lines 212-495) that the plan marks as removed or moved.
- Missing input: nothing blocks. The open questions of the Notion page (alpha or 3.0 only; the refusal of an earlier database; the first release that needs a fresh installation; the Kubernetes tab) are already raised and are not asked again.
- Route: Step 1, 2, 2.7, 3. Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar, no redirects mechanism (Step 7 skipped), build `cd docs && pnpm run build`.
- Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

## Gate summary: audit (Step 2) and comparable docs (Step 2.7)

Audit of the whole page (what each section does today):

| Lines | Section | Finding |
| --- | --- | --- |
| 8-26 | Danger notice and opening | Correct in substance. The notice says "the notes of each release say whether it needs a fresh installation" with no release named (TODO kept). Missing: what is deleted besides runs and plans (stored credentials, schedules, accounts, adapter versions, Prefect history). |
| 28-40 | Before you upgrade | Sound. The link text "When the outcome of a write is uncertain" does not match its target heading. |
| 42-71 | Choose and pin the release | Sound. The Compose sentence "can require services, settings or a schema" repeats `container-image.mdx` and is not verifiable in the Compose file; the file states that `VERSION` defaults to its own release (`docker-compose.yml` lines 15-17). |
| 73-117 | Run the upgrade | Sound; Kubernetes bullets verified in the chart (see below). |
| 119-167 | "Change the image of a Compose deployment" and "Changes when you move to the release that reports plan problems" | Duplicates "Run the upgrade". The second part is text for a release that is not published; the plan moves it to the notes of that release (plan line 3153). Removed. |
| 169-210 | Replace the installation with a fresh one | Says durable state is in two volumes; `docker-compose.yml` lines 517-524 has a third, `sync-worker-adapters`. |
| 212-359 | Stop, restart, reset (Compose) | Duplicates the reset above, holds the "alpha" wording that the plan removes ("Resetting this alpha", plan line 3157), the paragraph about an earlier alpha that ran Prefect from the Prefect image (plan line 3158), and a section on plan approval. The stop, restart and configuration check text is on no other page and is linked from `troubleshoot.mdx` and `dev/knowledge/sync-architecture.md` (anchor `stop-restart-and-reset`). |
| 360-495 | Kubernetes tab, second half | Duplicates "Run the upgrade"; holds one-cluster timing numbers (not carried over), `credentials.bearerTokens` (plan line 3156: removed), "During the alpha". |

Inbound anchors that stay: `before-you-upgrade`, `run-the-upgrade`, `reset-the-deployment`, `stop-restart-and-reset` (from `get-started/install.mdx`, `deploy/install/overview.mdx`, `deploy/troubleshoot.mdx`, `deploy/maintain/v2-to-v3.mdx`, `history-and-recovery/overview.mdx`, `dev/knowledge/sync-architecture.md`). Page path stays (sidebar, `tests/compose/test_documentation.py`).

Facts checked against the code at branch head (3.0.0a7):

1. A product database from an earlier build is refused. `infrahub_sync/product_store/store.py` lines 519-558 and 1224-1245 (message and the `EarlierProductDatabaseError`); `infrahub_sync/service/bootstrap.py` lines 413-424 and 462-465: the start-up job `sync-bootstrap` logs the message, then `refused: product-database-from-earlier-build`, and exits 1. `docker-compose.yml` lines 264 and 360: `sync-api` and `sync-worker` depend on `sync-bootstrap`. The check changes nothing in the product database; the job steps before it (bucket, work pool, Prefect deployment) have already run (`bootstrap.py` lines 395-424). The store has no migration: a new column reaches only a new database (`store.py` lines 519-526). The columns it refuses today include the plan approval columns and `package_checksum`, which every earlier alpha created (lines 549-566).
2. The refusal also covers configuration names shared by several configurations (`DuplicateConfigurationNamesError`, `store.py` lines 1247-1262).
3. Terminal values of `execution_state`: `completed`, `failed`, `cancelled`, `abandoned`, `interrupted` (`product_store/models.py` line 154; `client/models.py` line 31; `cli.py` line 1458 prints `terminal_state` or else the provider state).
4. The CLI fails with a `protocol` finding when a response lacks what it expects, and with `compatibility` when the Sync API does not offer `v3-unstable` (`client/client.py` lines 2097-2103; `cli.py` lines 369-377 and 450-451). The earlier statement "an earlier CLI cannot read some responses of a newer Sync API" came from one release; the general fact is the two findings.
5. Compose volumes: `postgres-data`, `object-store-data`, and `sync-worker-adapters` (installed adapter versions, recoverable) (`docker-compose.yml` lines 517-524). `object-store-init` changes the owner of the object store volume to 65532:65532 when it differs (lines 131-149).
6. Kubernetes chart (local checkout `infrahub-helm-sync-chart`, branch `feat/infrahub-sync-chart`, not published; `appVersion` 3.0.0a5): the bootstrap Job name ends with a hash of the image, its environment, the credentials Secret and CA ConfigMap checksums, the `bootstrap` values, the chart version and other pod-template values (`templates/_helpers.tpl` lines 531-565, `templates/bootstrap-job.yaml` lines 1-12); a plain Job, not a Helm hook; the worker uses `Recreate` (`templates/worker.yaml` line 13); PostgreSQL and the object store are StatefulSets with `volumeClaimTemplates`; `--wait --wait-for-jobs --timeout 10m` is the chart README's install command. The Sync API pod refuses to start until the bootstrap record names its version (`infrahub_sync/service/serve.py` line 195-221; `deploy/install/overview.mdx` lines 63-100).

Comparable docs (Step 2.7): I read the plan's model page, `docs/docs/deploy-manage/maintain-upgrade/upgrade/overview.mdx` of the Infrahub repository. It opens with what to do before an upgrade (upgrade path, backup, release notes), then says what the upgrade runs, step by step. This page follows that order (before, then what the upgrade does) and states the data consequence first because Infrahub Sync has no backup procedure to point to. Infrahub's page has a backup step and a supported upgrade path; this page records both as not available (backup TODO kept; upgrade path unknown).

Gaps:

- Sourceable and added: what a fresh installation deletes (accounts, stored credentials, schedules, adapter sources and versions, Prefect history) from the product tables (`store.py` `CREATE TABLE` names) and the Compose databases; the third volume; the alternative of a new directory that keeps the old volumes (`get-started/install.mdx` lines 137-141); the exact refusal text and where a reader sees it.
- Not sourceable (kept as TODO or question): which release first needs a fresh installation and where its notes say so; whether any later release keeps records (INFP-663); whether the Kubernetes tab stays before the chart is published; the situation paragraph (reasoned from the plan's sources).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

## Gate summary: outline (Step 3)

- Scope options. Asked for: the page from the plan (80 to 130 lines). Fuller: also remove the duplicated procedures on the other pages. Chosen: the page only, because the brief forbids editing other pages. Everything on this page that another page already holds is removed from this page; what no other page holds (stop, restart and the configuration check) stays, shortened, under `stop-restart-and-reset`. This makes the page longer than the plan's 130 lines. Reported under "Changes needed elsewhere".
- Pattern: single-page merge of a how-to (`decision-rules.md`, `single-page-merge.md`). Steps are numbered only where the order is a dependency (Before you upgrade).
- The why-layer (reasoned, labelled with the existing TODO): a team that runs Infrahub Sync for months needs the history of each sync; today the only documented path resets it.
- Tutorial test: not a tutorial. No pull request scope change.

Section plan (every line is something the page states):

1. Front matter `description`: one sentence.
2. Danger notice: no in-place migration; a release that changes the stored records needs a fresh installation, which deletes the listed records; start-up refuses the earlier database and changes nothing; the notes of each release say which; no upgrade or return is verified.
3. Situation paragraph, planned-not-available paragraph, V2 pointer; TODOs kept (alpha or final; first release that needs a fresh installation, now with the refusal as the fact).
4. `## What an upgrade keeps and a fresh installation deletes`: kept: the PostgreSQL and object store volumes; deleted: the list; the refusal and how a reader recognises it; the new-directory alternative.
5. `## Before you upgrade` (numbered, dependency order): release notes; stop new syncs and wait for terminal execution states; copy what is needed (`.env`, configuration files, saved output); recover an uncertain write first (link target to `recover.mdx#find-which-case-the-sync-is-in`).
6. `## Choose and pin the release` (tabs): Compose `VERSION` and the file of the same release; Kubernetes chart version versus `appVersion`, `image.tag`, minimum Sync version; then the CLI paragraph (version and the two findings).
7. `## Run the upgrade` (tabs): Compose command and what Compose recreates; Kubernetes command and three facts (Job name hash; Sync API pod waits; no requests before the command returns).
8. `## Replace the installation with a fresh one {#reset-the-deployment}` (tabs, danger): Compose command, cold start, project name; Kubernetes uninstall and claim deletion; after: set up again in dependency order: accounts, adapter versions (`missing-adapter`), stored credentials (`credential-not-found`), configurations, schedules.
9. `## After the upgrade`: check health (link), compare a retained configuration.
9b. Plan approval (added after review of the plan entry, plan line 3141): a short subsection "An earlier alpha with plan approval" under section 4: approval removed, review through a schedule with branch review, link text "Review changes in a Proposed Change".
10. `## Stop, restart and reset a Compose deployment {#stop-restart-and-reset}`: stop and resume; restart `sync-api` and `sync-worker`; short pointer to the reset section.

Not on this page: notes for the release that reports plan problems (plan line 3153: its release notes); `credentials.bearerTokens` upgrade (plan line 3156); the earlier-alpha Prefect image paragraph (plan line 3158); one-cluster timing numbers; a write with an unknown result (`history-and-recovery/recover.mdx`).

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/decision-rules.md`, `03-patterns/single-page-merge.md`, `01-principles/tutorial-shape-test.md`. Not read, with the reason: `03-patterns/overview-page-content.md` and `03-patterns/comparison-page.md` (the page introduces no capability and is not a "which do I use" page); `03-patterns/section-wide-migration.md` (one page moves); `02-workflow/step-5-sidebar.md` and `02-workflow/step-7-redirects.md` (no sidebar or URL change).

## Gate summary: draft (Step 4)

Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`. Tab order follows the sibling pages: Docker Compose first (default), Kubernetes second, `groupId="installation"`.

Rules read for build and ship: `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`.
