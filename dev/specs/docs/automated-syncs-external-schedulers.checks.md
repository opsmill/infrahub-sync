# Checks: Start syncs from cron, CI or an orchestrator

Subject walk: 52 sentences and list items listed. Verb walk: 14 non-technical verbs listed. Rewritten: 0.

## Subjects and verbs

Opening: A schedule / is; (imperative) Start; teams / wrapped, parsed; your tool / starts, checks.
What the tool does: Infrahub Sync / records, keeps; Your tool / decides; the sync / writes; Only a schedule / can write; Infrahub Sync / does not repeat, sends; Your tool / must check; The overlap policy / does not apply; Infrahub Sync / writes; a `sync` / waits, writes nothing, fails; (imperative) Start.
Access: (imperative) Give; The token / belongs; every account / can start; (imperative) Create, keep; The credentials / stay stored; the sync configuration / names; The tool / receives; (imperative) see.
Tabs: Each tab / starts; The CLI / accepts; The Python client and the HTTP API / need; The CLI / waits, polls; the flags / change; The command / exits; the sync / continues; `--no-wait` / returns, prints; the CLI / prints; The line / names; `wait_for_run` / raises, returns; The service / answers; (imperative) Read; The sync / succeeded; the service / answers.
Run: A cron entry / runs; Cron / starts; the entry / must set; Cron / captures; A CI job / runs, fails; The CI system / sends.
`--yes`: A cron entry / has; `sync` / asks, sends nothing, prints, exits; A `sync` / stops, writes nothing, exits; The outcome / is; A person / reviews, applies.
Retry: A CI job / repeats; (imperative) Send; the service / returns; The HTTP API / requires; The CLI / generates, prints; (imperative) Use; a repeated key / does not start.
Interval: Each sync / reads, writes; (imperative) Choose, make; A cadence / starts again, gives; A sync / runs; (imperative) change.
All subjects can perform their verbs.

## Verbs and expressions

keeps (a plan), stay stored, names (a credential), polls, continues (on the service), repeats (a failed step), starts again at midnight, gives (a shorter gap), "gets its turn", "send the failure to a person", "waits ... for", "reviews", "stops after its plan", "keep the token in the secret store". Replaced: none; each was checked against its literal meaning.
Rewrites made: "gets its turn" kept; "does not get its turn" is plain English for failing to take the write guard within the wait.
