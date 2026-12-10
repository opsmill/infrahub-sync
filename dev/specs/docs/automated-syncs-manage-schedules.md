# Outline: Manage schedules (second pass)

Page: `docs/docs/automated-syncs/manage-schedules.mdx`. Plan entry: plan.txt lines 1930-1991 ([plan](https://app.notion.com/p/opsmill/Infrahub-Sync-3-0-documentation-plan-42a228b83025812a9d7cc04648eb4d93)).
Code source key: `svc` = `infrahub_sync/service/schedules.py`, `cli` = `infrahub_sync/cli.py`, `store` = `infrahub_sync/product_store/store.py`, `fe` = `frontend/src`.

## Gate summaries

Step 0 (triage). Reorganizing existing docs: the page held an 87-line draft followed by about 200 lines of the old `orchestration.mdx` web interface text, so every action table and the check table appeared twice. Missing input: none that blocks. Route: Steps 1, 2, 2.7, 3. One local branch.
Rules read since the last gate: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`.

Step 2 (audit). Findings on the existing page, by section:
- Actions table (twice): omits the settings plan-only and write target, which `change` accepts (`cli` 3484-3516, `svc` 725-766); omits that pause of a non-active schedule, resume of an active one and a second delete change nothing, and that take-over leaves a paused schedule paused (`svc` 777-872).
- "Change to a newer version": omits the refusals that apply when the new version is chosen (`svc` 747-757, 1435-1558).
- Stop reasons: correct (`store` 3877-3927, 11071-11099, `cli` 3122-3128). The adapter TODO is answered by `cli` 3284-3305 and by `docs/docs/deploy/install/adapters.mdx` ("Schedules whose runs are refused for their adapter").
- "The Schedules page in the web interface" (about 150 lines, appended): describes every screen and form. Stale text: the buttons "Change the write target" do not exist (`fe/domain/schedule-page.ts` 102-131). The cadence helper and the create form belong to "Schedule syncs".
- Check table (twice), 5 rows, correct against the routes; no Python column.
- The TODO about PR #463 and #466: both merged (9 and 8 December 2026); the code grants every account the schedule permissions (`infrahub_sync/account_roles.py` 74-96).
- Stale elsewhere: `docs/docs/reference/python-api.mdx` line 101 and the docstring of `take_over_schedule` (`infrahub_sync/client/client.py` 951-958) say the caller must be an administrator; the service accepts every account (`svc` 849-872, 1186-1189).
Inbound anchors kept: `#check-a-schedule-in-every-interface`, `#why-a-schedule-stopped-and-how-to-restart-it`, `#the-schedules-page-in-the-web-interface`, `#change-a-schedule-to-a-newer-version`.
Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`.

Step 2.7. Code accuracy pass done for every claim kept (sources in the checks file). Domain lifecycle (create, change, pause, resume, delete, take over, stop, restart): create is on "Schedule syncs"; the stop is automatic and covered. Comparable docs (Prefect schedules, Kubernetes CronJob suspend): not read; the page is a how-to on this product's actions and nothing on it depends on a comparison. Adjacent mechanism a reader could choose: pausing versus deleting. The page says what each keeps. Not sourceable: none asked.
Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`.

Step 3. Scope options: (a) remove the duplicates and fix the facts (about 90 lines); (b) also add the Python tab, the refusals of a version change and the adapter pointer, and cut the web interface section to what a decision needs (about 150 lines). Recommendation: (b), because the page gives the same answer twice today and one copy is stale. Left out on purpose: the create and change form fields, the cadence helper and the preview (the form's own labels explain them; creating is on "Schedule syncs"); screenshots (prose is enough).
Sections:
1. Opening: situation, who can act, owner rule. Sources: `svc` 762-766, 826, 866-867; `account_roles.py` 74-96.
2. Actions table plus tabs (web, CLI, Python client, HTTP API). Sources above; routes `schedule_routes.py`; Python `client.py` 920-960.
3. Change a schedule to a newer version, with refusals. Sources: `svc` 1435-1558, `cli` 3311-3315.
4. Why a schedule stopped (two reasons, what restarts, what does not count), adapter pointer. Sources: `store`, `cli` 3122-3128, 3284-3305.
5. Why a change may not take effect at once. Sources: `svc` 124-134, 963-991.
6. The Schedules page in the web interface (condensed). Sources: `fe` as cited in the checks file.
7. Check a schedule in every interface. Sources: `cli`, `client.py`, `docs/docs/reference/sync-http-api.mdx` 1530-1545.
Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`.

Steps 9 and 10: see the report of the page agent; checks in `automated-syncs-manage-schedules.checks.md`.

## Open questions

See `automated-syncs-manage-schedules.questions.md`.
