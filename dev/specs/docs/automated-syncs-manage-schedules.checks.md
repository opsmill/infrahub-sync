# Checks: Manage schedules (second pass)

Subject walk: 58 prose sentences, list items and table cells listed; verb walk: 14 expressions. Rewritten: 3 (removed "the reason given when it was paused", which no code sets; "Run a sync" link text; "Credential Manager or an administrator").

## Subject and verb of each sentence (summary by section)

Opening: A schedule / starts, sends; you / check, change, restart; Every signed-in account / can act; An account / becomes the owner; the next syncs / run as.
Actions table: Change / changes; The schedule / keeps; A change / makes you owner; Pause / starts no sync; Resume / makes; Delete / starts no sync; The record and syncs / stay; A sync in progress / is not cancelled; Take over / makes; A paused schedule / stays paused; A deleted schedule / accepts no action.
Tabs: its page / offers; Each action / opens a dialog; Delete and Take over / state; Each command / takes; schedules change / needs; The routes / are; A change / takes.
Newer version: A schedule / keeps running; schedules list and show / print; the resource / holds; the page / offers; Sync API / refuses; table cells (cause, fix).
Stopped: A stopped schedule / starts no sync; schedules show / prints; table cells; A sync that succeeds / sets; A skipped start ... / do not change the count; A schedule whose latest sync was refused / stays active; show and list / print; the page / does not show.
Not at once: the Sync API / stores, cannot confirm, answers; The change / is stored; syncs / can start; show / prints; the resource / has; the task manager / is Prefect; status card / shows.
Web interface: Schedules / is shown; The list / starts; A card / states; Active and Paused / follow; tabs / show; search / finds; Next starts / lists; the status card / states; the page / has; timeline; History / lists; Show all events / adds; Load older events / reads; The runs list / marks; The page of a configuration / has.
Check: Infrahub Sync / sends no notification; table cells; schedules list and show / write; a warning / does not change; docs pages / describe.
All subjects can perform their verbs; "Infrahub Sync sends no notification" is a statement of absence the product owner's plan states.

## Verbs and expressions

takes over, becomes the owner, keeps, stays (a record, paused), leaves (in Infrahub), hands (handed to Prefect, quoted from the CLI), restarts, sets back to zero, matches (Prefect matches the stored schedules; literal), refuses, stores nothing, lists, shows, "Needs action" (product label), "Now" marker (product label). No replacement needed beyond the three rewrites.

## Claim sources (file:line, code at branch head)

- Every account manages every schedule: `infrahub_sync/account_roles.py` 74-96; `service/schedules.py` 1186-1189.
- Owner rule: `service/schedules.py` 762-765 (change, active only), 826 (resume), 866-867 (take over).
- Change settings: `product_store/models.py` 738-747; `cli.py` 3484-3516.
- Pause/resume/delete/take-over no-ops and refusals: `service/schedules.py` 777-872, 1029-1032; deleted accepts only delete.
- Delete output and `open_branch`: `cli.py` 3607-3628; `docs/docs/reference/sync-http-api.mdx` 2370-2373.
- Stop reasons and count: `product_store/store.py` 3877-3927, 5485-5505, 11071-11099; `models.py` 1440; `cli.py` 3122-3128; resume refusal `service/schedules.py` 800-826, 1150-1157.
- Adapter warning: `cli.py` 3284-3305, 3321-3324; no frontend reference to `waiting_for_adapter_action` (grep of `frontend/src`, tests and generated types excluded).
- Version change refusals: `service/schedules.py` 1444-1463, 1470-1512, 1536-1543, 1159-1167; newer-version warning `cli.py` 3311-3315.
- 503 and task manager text: `service/schedules.py` 124-134, 963-991; `cli.py` 3325-3326; `frontend/src/domain/schedule-page.ts` 44-45.
- Web interface: `frontend/src/domain/schedule-list.ts` (tabs, needs action, 8 starts), `schedule-page.ts` (status card, 5 runs), `features/schedules/SchedulePage.tsx` 47 (5 starts), `ScheduleHistory.tsx` and `api/queries.ts` 397-417 (50 events, show all), `ScheduleActionDialogs.tsx` (dialog text), `schedules.ts` (take-over shown only to a non-owner), `routes/__root.tsx` 541-549 (nav order), `features/runs/RunsTable.tsx` 172-185, `ScheduleLine.tsx` 62-105.
- Python client methods: `infrahub_sync/client/client.py` 795-1018; takes ids only (`_identifier`).
- Check routes: `docs/docs/reference/sync-http-api.mdx` 1530-1545.
