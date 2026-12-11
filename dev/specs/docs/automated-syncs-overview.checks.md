# Checks: Overview of Automated syncs (`docs/docs/automated-syncs/overview.mdx`), revision 2

Subject walk: 41 prose sentences and list items. Verb walk: 16 non-technical verbs. Rewritten: 3.

## Subjects and verbs

Opening: A schedule / starts; Each scheduled sync / appears; You / can start.
Situation: changes / appear; Infrahub Sync / had no scheduler; A cron entry, a CI job or a workflow tool / ran; the V2 documentation / told; such a script / stops; the source system and Infrahub / differ; automation / works. (You) choose; a worker / starts.
Ways: A schedule is recommended; (imperative) Choose; each way / is described. Schedule: a worker / starts; The Sync API / is not involved; Prefect / stores; Infrahub Sync / applies, records. External: a system you run / starts; (you) maintain; the sync / must start. Handler: a service you run / receives, starts. A schedule / starts; an event handler / starts (by time, by a change); starting a sync from an Infrahub event / is planned; It / is not in this release.
Write target: You / choose; each sync / writes, opens; your team / reviews, merges; A Proposed Change / is; Infrahub Sync / has no plan approval; each sync / writes; nobody / reviews. A schedule / can save; the next sync / would change; Only an Infrahub destination / has branches; the Sync API / refuses; you / choose.
Cadence: Each sync / reads, writes; syncing only changed records / is planned; (you) Choose; A large source / limits; each sync / must end; The shortest cadence / is; the overlap policy / skips or waits; a missed start / costs little; the next sync / writes; A cadence / starts, gives.
Notifications: Infrahub Sync / sends no notification; a schedule / does not replace; (you) Check; notifications / is not decided; A schedule / does not start; its next start / runs; (you) Read; (you) see.

All subjects can perform their verbs. "A missed start costs little" is a state with a reasoned consequence, marked in a TODO. Rewritten: "Whether notifications will be added" kept; replaced "takes no part" (earlier round) and, this round, "had to start ... from wrappers" with the V2 documentation wording, and "run again" with "start again".

## Verbs and expressions

appears in, had no scheduler, wrap (the V2 documentation's word, kept for a script around a cron entry), stops running, differ, works from, stores, is not involved in, applies (a policy), records (a missed start), writes to, reviews and merges, replace, limits, costs little, divide a day, gives (one shorter gap), starts again at midnight, skips, finish (a write).

Replaced: none this round beyond the earlier ones; "costs little" kept because it is literal about work lost.
