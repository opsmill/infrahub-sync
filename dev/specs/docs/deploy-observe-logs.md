# Outline: Read logs (`docs/docs/deploy/observe/logs.mdx`)

Plan entry: plan.txt line 3028 (https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93).
Branch: `docs/outline-section-deploy-b`, built on `docs/v3-adapter-pages` (24b945dac). The page does not exist yet (plan status `[missing]`); the content exists in compose-deployment.mdx and is gathered here.

## Decision

- Kind of work: new page. Page type: how-to, with a tab for each interface for the log of one sync, and a tab for Docker Compose and Kubernetes for the logs of the services.
- Length: 70 to 110 lines (plan line 3076). One example line of each log, no long output.
- Pattern: single page. Placement: Deployment, observe (docs-navigation-map.md, "Run & observe").
- What the research changed: line numbers in the plan point at old paths. The current sources are compose-deployment.mdx 1465-1524 ("Logs", "How long run logs are kept", "Event order and container clocks"). Kubernetes pod logs have no procedure on kubernetes.mdx (only `kubectl logs ... --previous` at line 73), so the Kubernetes tab is thin (question 3).
- Pull request scope: one pull request for the four pages of this group.

## Reader and situation

- Reader: the person who runs Infrahub Sync for their team, after a sync failed, after the Health page showed a part down, or when OpsMill support asks for the logs (plan line 3032).
- Reader question: where are the logs of the Sync API and the workers, and how long are sync logs kept?
- Why-layer (sourced): syncs run on schedules with nobody watching; a team needs the lines Infrahub Sync wrote for one sync or for a whole service. Source: Comprehensive Discovery Brief, row "No durable history, audit, or clear failure state" (https://app.notion.com/p/f73228b8302583f5b07d01653a5f5871), as cited in plan line 3034. The plan's statement that web-interface logs are "hard to read in this first version" has no cited source; the outline leaves it out.

## Sections

| # | Heading | What the section states | Sources |
|---|---|---|---|
| 1 | Opening | There are two kinds of log: the log of one sync, which Infrahub Sync shows in every interface, and the logs of the services (Sync API, workers, Prefect server, PostgreSQL, object storage), which the container platform keeps. Choose by question: what happened in one sync, or why a service stopped. | compose-deployment.mdx:1465-1487 |
| 2 | Read the log of one sync (tabs: web interface, CLI, HTTP API) | CLI: `infrahub-sync runs logs RUN_ID` prints each line with time, stage, level and message; `--follow` prints new lines. `infrahub-sync events --run-id RUN_ID` lists each request the Sync API accepted or refused and each stage result. Web interface: the page of the sync shows the log of each step. HTTP API: `GET /runs/{run_id}/logs` returns only the lines Infrahub Sync wrote, not those of Prefect. | infrahub_sync/cli.py:2850-2860, 2931-2950; compose-deployment.mdx:1465-1487; reference/sync-http-api.mdx (the plan cites lines 1095-1100 and 1154 at the old path; the line is to be found again); frontend/src/features/runs/RunTimeline.tsx |
| 3 | Read the logs of a service | Docker Compose: `docker compose logs --no-color --tail 200 [service]`, for example `sync-worker`. Kubernetes: the pod log. Infrahub Sync writes text in the form `LEVEL \| infrahub-sync \| event key=value`, not JSON. One example line. | compose-deployment.mdx:1465-1471, 1003; infrahub_sync/log.py:13 (`SERVICE_LOG_FORMAT`); kubernetes.mdx:73; PR #451 |
| 4 | What the logs hide | Credentials are removed from sync failures before anything is written, except values shorter than six characters, which still appear. | infrahub_sync/execution.py:135 (`MIN_SECRET_LENGTH = 6`); plan line 3045 |
| 5 | How long the log of a sync is kept | The Sync API reads the log from the Prefect flow runs of the sync. The Compose file sets neither Prefect setting, so every flow run is kept. To delete old ones, set `PREFECT_SERVER_SERVICES_DB_VACUUM_ENABLED` to include `flow_runs` and set `PREFECT_SERVER_SERVICES_DB_VACUUM_RETENTION_PERIOD` (seconds) on `prefect-server`, in `docker-compose.override.yml`. After that, `runs logs` fails with `log-expired`; the record, results, files and events of the sync stay. Infrahub Sync never deletes a flow run itself. | compose-deployment.mdx:1489-1515; infrahub_sync/service/service.py:1662-1681 |
| 6 | Clocks on separate hosts | When the Sync API and the workers run on different hosts, synchronize their clocks, for example with NTP; otherwise the events of a sync can be listed in the wrong order. | compose-deployment.mdx:1516-1524 |
| 7 | Related pages | Check health (find the part that is down first); Recover a failed sync; planned pages "Find a request in the API log" (INFP-785) and "Forward logs to a logging platform" are named only as planned in the plan, not linked. | plan lines 3071-3075 |

Flagged in the outline:

- Section 5: the Prefect defaults (vacuum `events`, retention 90 days) are stated on compose-deployment.mdx:1496-1498 as Prefect's. The page states them only if a source other than that page confirms them (not checked in Prefect). Marked not verified.
- Section 3: the plan says `docker compose logs` shows service logs; compose-deployment.mdx:1003 shows the same command in a table of procedures.

## Corrections ledger

No corrections from the user yet.

## Gate summaries

Step 0 (triage). Kind of work: new page from existing content. Missing: nothing blocks the outline. Route: Step 1, 2, 2.7, 3. Pull requests: one. Rules read: shared with the "Check health" outline: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Read: compose-deployment.mdx 1465-1524, day-2-operations.mdx 43, kubernetes.mdx 64-73, orchestration.mdx 638 (a sentence "Forward the worker's logs to your logging system."), troubleshoot.mdx 15. Gap: no Kubernetes log procedure. Rules read: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Step 2.7 (comparable docs and code). Comparable page: the plan's model page (Infrahub `activity-log.mdx`); no external product page read. Code checked: log.py (format), execution.py (six characters), cli.py (`runs logs`, `events`, `--follow`, `--run-id`), service.py (`log-expired`, HTTP 410). Differences from the plan: none found in these behaviors. Domain lifecycle: the log of a sync is read, followed, kept and deleted by Prefect; the page covers all four. Rules read: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3 (outline). Scope: new page, sections 1 to 7. Placement: Deployment, observe. Pattern: single page. Why-layer: sourced. Tutorial verdict: not applicable. Pull request scope: one. Rules read: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`.

## Open questions (only the user, the product owner or a maintainer can answer)

1. Capabilities page and the messaging brief FAQ ("What gets logged?") describe log forwarding as built (INFP-775), but forwarding does not exist yet (plan line 3078). Should orchestration.mdx line 638 ("Forward the worker's logs to your logging system.") be removed or linked to this page?
2. Does a Kubernetes installation keep flow runs the way the Compose file does? Not known. Source: plan line 3080; kubernetes.mdx sets no Prefect vacuum setting that a search found.
3. What should the Kubernetes tab say about service logs? kubernetes.mdx documents only `kubectl -n infrahub-sync logs <pod name> --previous` (line 73).
