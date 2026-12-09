# Checks: Schedule syncs (`docs/docs/automated-syncs/schedule.mdx`)

Subject walk: 52 prose sentences and list items listed. Verb walk: 18 non-technical verbs listed. Rewritten: 4.

## Subject and verb of each sentence

Opening: A schedule / holds; a worker / starts; (imperative) Create; nobody / is present (imperative "decide").
What a schedule holds: The shortest cadence / is; A sync configuration / has; (imperative) change; A schedule / keeps; the schedule / starts (daylight-saving).
Who the sync runs as: A scheduled sync / runs as; Each scheduled sync / is recorded; The owner's account / must stay enabled; Prefect / stores; a Sync worker / starts; The Prefect server and a worker / must be running; The Sync API / is not involved; a start / happens.
Where the sync writes: (imperative) Choose; each sync / writes; Your team / reviews, merges; The merge / is the review; Infrahub Sync / has no plan approval; each sync / writes (default-branch); Nobody / reviews; the left-out setting / decides; a sync / does; the sync / stops, writes nothing; its outcome / is; the sync / writes; The setting / does not apply; the Proposed Change / is the review; A person's edit / is deleted.
Previous sync: The overlap policy / applies; `reject` / skips, records; A skipped start / is not a failure; `queue` / makes; At most one start / waits; you / see.
Missed start: A start / is missed; the worker / handles; it / is late; one sync / starts; no sync / starts; the start / is recorded; the start / waits; the worker / tries; The wait / creates no sync, does not count.
Stops: A schedule / stops, starts nothing; A stopped schedule / sends no alert; the link names the page that describes restarting.
Create: (imperative) Choose; Keep; The answer / shows; The Schedules page / shows; Each sync / appears.
Refusals: The Sync API / refuses, stores nothing; table cells (7 causes, 7 fixes, read as prose); the Sync API / stores, cannot confirm, answers; Prefect / may store; The Sync API / matches; `schedules show` / prints; The task manager / is Prefect.

All subjects can perform their verbs.

## Verbs and expressions

holds (a version), starts (a sync), runs as, is recorded with, stores, is not involved in, writes to, the merge is the review, is deleted (an edit), skips, makes (the start wait), is missed, handles (a missed start), tries again, creates (no sync), stops, matches (Prefect), keeps (a version).

Replaced: "holds" to "stores" for Prefect (3 places); "takes no part" to "is not involved in"; removed "The sections below describe each case" (layout-referential).
"The merge is the review" is kept: it states what the product relies on, and the page gives the reason (no plan approval).
