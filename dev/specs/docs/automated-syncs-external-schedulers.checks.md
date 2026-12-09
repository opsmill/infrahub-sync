# Checks: Start syncs from cron, CI or an orchestrator (`docs/docs/automated-syncs/external-schedulers.mdx`)

Subject walk: 36 prose sentences and list items listed. Verb walk: 11 non-technical verbs listed. Rewritten: 0.

## Subject and verb of each sentence

Opening: A schedule / is (the recommended way); (imperative) Start; the CLI / was; teams / wrapped, parsed; your tool / starts, checks.
What the tool does: Infrahub Sync / records, keeps; The tool / decides; The overlap policy / does not apply; the tool / must not start; Infrahub Sync / does not repeat, sends no alert; The tool / must check.
Access: (imperative) Give; The credentials / stay stored; the configuration package / names; No container / receives.
CLI tab: The CLI / waits, polls; `--wait-timeout` and `--poll-interval` / change; The command / exits; the sync / continues; `--no-wait` / returns, prints.
Python tab: `wait_for_run` / raises.
API tab: the API / answers; (imperative) Read.
After tabs: A cron entry / runs; A CI job or an orchestrator task / runs, fails the job.
`--yes`: A cron entry or a pipeline / has no terminal; `sync` / asks, sends nothing, prints, exits; A `sync` / stops, writes nothing, exits; The outcome / is; a person / reviews.
Retry: A CI job or an orchestrator / repeats; (imperative) Send; the service / returns; The CLI / generates, prints.
Interval: Each sync / reads, writes; (imperative) Choose, make; no overlap policy / protects; A cadence / starts again, gives.

All subjects can perform their verbs.

## Verbs and expressions

wrapped (the CLI in scripts), parsed, stays stored, names (a credential), polls, continues (on the service), fails (a job), repeats (a failed step), protects, starts again at midnight, gives (a shorter gap), "reviews the records".

Replaced: none; the verbs were checked and kept. "Protects" is used for "prevents two syncs from overlapping"; the sentence names the mechanism.
