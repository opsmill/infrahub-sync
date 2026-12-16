# Outline: Check health (`docs/docs/deploy/observe/health.mdx`)

Plan entry: plan.txt line 2972 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
Branch: `docs/outline-section-deploy-b`, built on `docs/v3-adapter-pages` (24b945dac). The page does not exist yet; its content is merged from existing places.

## Decision

- Kind of work: new page that merges existing content (plan status `[merge]`). Page type: how-to, with tabs for the web interface, the HTTP API and the Python client.
- Length: 90 to 140 lines (plan line 3014). One table of results and next actions, one example request, no full JSON response.
- Pattern: single page, no spokes. Placement: Deployment, observe (plan "Page:" line). docs-navigation-map.md puts "Run & observe" under Deployment & Management.
- What the research changed: the plan cites line numbers from commit 7013bdf6 on pages at their old paths. Those pages moved in #476, so this outline cites the current files at `docs/v3-adapter-pages`.
- Pull request scope: one pull request for the four pages of this group. Items left to other pages are under "Related pages" and in the plan entry's "Deliberately elsewhere".

## Reader and situation

- Reader: the person who runs Infrahub Sync for their team. A sync did not start and they check whether the service is up, or they connect Infrahub Sync to the team's monitoring (plan line 2976).
- Reader question: is Infrahub Sync running and able to take a sync, and if not, which part is down?
- Why-layer (sourced): syncs run on schedules with nobody watching, so a team needs a check that tells them a part is down before data stops arriving in Infrahub. Source: shaping brief, "Problem 1" (https://app.notion.com/p/f38228b8302583f5b07d01653a5f5871), as quoted in plan line 2978.

## Sections

| # | Heading | What the section states | Sources |
|---|---|---|---|
| 1 | Opening | `GET /api/health` reports whether the parts that Infrahub Sync depends on answer and whether enough workers are alive to take a sync. Result: `healthy` (HTTP 200) or `unhealthy` (HTTP 503). | compose-deployment.mdx:1375-1381 |
| 2 | What the check covers | Four components: `database` (product database), `object_store` (bucket), `task_manager` (Prefect server), `task_manager_db` (Prefect database); and workers: `workers.live_workers` against `workers.minimum`. It does not check the connection to a source system or to the system a sync writes to. | compose-deployment.mdx:1388-1395; infrahub_sync/service/health.py:1-5; "does not check" is in plan line 2987 |
| 3 | View the result (tabs) | Web interface: select the state of the service in the header, then **Open the Health page**; it shows the workers online and required, the syncs waiting for a worker, and the live and stale workers of the last 24 hours, and reads the report every 15 seconds. HTTP API: `GET /api/health`, no sign-in. Python client: `get_health()`, no token. `docker compose ps` for each container. No CLI tab, because the CLI has no health command. | day-2-operations.mdx:11-20, 36-41; compose-deployment.mdx:1368-1387; reference/python-api.mdx:38-45; frontend/src/features/health/HealthPage.tsx; infrahub_sync/client/client.py:408; PRs #448 and #453 |
| 4 | Results and next actions (one table) | Rows: a component is `down`, with its error category (`timeout`, `connection_refused`, `connection_closed`, `name_resolution_failed`, `unavailable`, `unknown_error`); `live_workers` below `minimum`; `workers.state` is `unknown` because Prefect cannot read the work pool. A next action for each row. On Docker Compose one PostgreSQL holds both databases, so they go down together. | compose-deployment.mdx:1396-1407; day-2-operations.mdx:22-29; health.py:79-88 |
| 5 | A stale worker after a restart | The previous worker stays listed as `stale` and does not make the answer `unhealthy`; only `live_workers` below `INFRAHUB_SYNC_HEALTH_MIN_WORKERS` (default 1) does. A worker is `stale` after three heartbeat intervals or 30 seconds, whichever is longer. | compose-deployment.mdx:1408-1417; day-2-operations.mdx:31 |
| 6 | Monitor with the check | Point monitoring at `/api/health`, alert on 503, and give the monitoring check a timeout longer than `INFRAHUB_SYNC_HEALTH_CHECK_TIMEOUT` (3 seconds by default). Do not use the check as a rule that restarts containers: every Sync API process depends on the same parts, so one outage would restart all of them. One example request: `curl -s http://127.0.0.1:8001/api/health`. | compose-deployment.mdx:1368-1372, 1426-1432; infrahub_sync/service/settings.py:77-105 |
| 7 | How quickly the answer changes | Times measured on one installation: `503` after 22 seconds when the worker container is paused, and within 2 seconds when the object storage or the Prefect server stops. A longer heartbeat interval lengthens the worker times in proportion. The page says these times come from one deployment with the Compose default heartbeat. | compose-deployment.mdx:1433-1463 |
| 8 | What Infrahub Sync does on its own | Each worker sends a heartbeat every `PREFECT_WORKER_HEARTBEAT_SECONDS` (10 seconds in the Compose file); the `sync-worker` container turns `unhealthy` when the worker process stops responding. Infrahub Sync sends no alert. | compose-deployment.mdx:178, 1433-1444 |
| 9 | Related pages | Read logs; Troubleshoot a deployment; Recover a failed sync; Service settings (the two settings); HTTP API reference (every field). | plan lines 3011-3013 |

Flagged in the outline:

- Section 8: the code default of the heartbeat is 30 seconds (infrahub_sync/service/worker.py:537). The Compose file and the chart set 10 (compose-deployment.mdx:178, kubernetes.mdx:359). The page states 10 as the value of the Compose file.
- The code runs a fifth check, `adapters`, that does not change the status or the HTTP code (infrahub_sync/service/health.py:7-11). Neither the plan nor compose-deployment.mdx:1388-1395 names it. See question 2.
- The plan says five pages carry this content today (plan line 3023). The new page replaces it and the other pages link here. Edits to day-2-operations.mdx (11-44) and compose-deployment.mdx (1368-1464) follow; the other three pages are not known (question 4).

## Corrections ledger

No corrections from the user yet.

## Gate summaries

Step 0 (triage). Kind of work: new page assembled from existing content. What is missing: nothing blocks the outline; the reader's situation is sourced. Route: Step 1, 2, 2.7, 3. Pull requests: one. Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read: compose-deployment.mdx 1368-1524, day-2-operations.mdx 11-44, reference/python-api.mdx 38-45, the header of health.py; a search of kubernetes.mdx found no health text. Gap: kubernetes.mdx names no health check and no probe. Inbound links: not searched beyond the plan's statement of five pages. Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Step 2.7 (comparable docs and code). Comparable page: the plan's model page (Infrahub `metrics.mdx`); no external product page was read for this outline. Code checked: health.py (components, error categories, `adapters` check), settings.py (defaults 3 and 1), worker.py (heartbeat default 30), client.py `get_health`. Difference from the plan: the `adapters` check. Sourceable gaps: none. Questions for the owner: below. Domain lifecycle: the service domain is not in the table; its operations here are check, view and monitor, all in the sections above. Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). Scope: new page, sections 1 to 9. Placement: Deployment, observe, per docs-navigation-map.md "Deployment & Management". Pattern: single page. Why-layer: sourced (shaping brief). Tutorial verdict: not applicable. Pull request scope: one. Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Open questions (only the user, the product owner or a maintainer can answer)

1. Does INFP-784 ("identify unhealthy components and workers on the health page") change the Health page before 3.0? Source: plan line 3022.
2. Should the page name the `adapters` check, which reports adapter versions and configurations that cannot run and does not change the status? Source: infrahub_sync/service/health.py:7-11; compose-deployment.mdx:1388-1395 does not list it.
3. How does a reader check health on Kubernetes? kubernetes.mdx has no text on `/api/health` or probes. Not known whether the chart defines probes. Source: search of docs/docs/deploy/install/kubernetes.mdx.
4. Which five pages carry the health check today, so that the others can link here? The plan names two. Source: plan line 3023.

## Round 2 (revision of the existing page)

Kind of work: reorganization of an existing page that had the same content twice (new sections plus the merged Compose sections, 265 lines). Scope: one page, 150 lines or fewer. Anchors kept with explicit ids: `#read-the-result-on-a-compose-deployment`, `#the-status-procedure-of-a-compose-deployment` (linked from troubleshoot, upgrade, v2-to-v3, install, service-settings).

Changes: duplicate tables and timing tables merged; `adapters` check named (resolved from `infrahub_sync/service/health.py:7-11`, `client/models.py:743-860`, `reference/sync-http-api.mdx` "The check `adapters`"); `workers.state` unknown makes the answer unhealthy (`client/models.py:727-740`); labels of the web page from `frontend/src/features/health/Board.tsx` and `routes/__root.tsx` (Healthy, Unhealthy, Up, Down, Online, Required, Executions waiting, Check again, Worker ready); refresh 15 s (`api/queries.ts:32`); timings from `dev/specs/archive/029-api-health/verification.md` lines 154-195; stale rule `service/orchestration.py:188-199`; sync-worker health check `docker-compose.yml` 416-440; defaults `service/settings.py:102-106`. The situation sentence is from the approved plan (Situation); the TODO is removed.

Open: Kubernetes (chart unpublished, TODO kept); INFP-784; INFP-777 (TODO kept).

Gate summaries (round 2). Step 0: reorganization of an existing page; route 1, 2, 2.5 (plan is the outline), 2.7, 3; one pull request. Step 2: page read in full, inbound links grepped (5 pages, 7 anchors). Step 2.7: code and 029 verification read; no external product page read for this round. Step 3: unchanged placement (Deployment, observe). Rules read: 01-principles/gate-discipline, no-customer-pii, corrections-ledger, product-terminology, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose, voice-and-tone, audit-rigor, spec-drift; 02-workflow/step-0, step-0.5, step-1, step-2, step-2.5, step-2.7, step-3, step-4, step-6, step-8, step-9, step-10, step-11; 04-infrahub/domain-lifecycles, docs-navigation-map. Not read: 03-patterns/* (single how-to page; no pattern or intro page), step-5 and step-7 (no sidebar or URL change), tutorial-shape-test (no tutorial).
