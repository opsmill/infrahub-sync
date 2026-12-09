# Checks: Glossary

Page: `docs/docs/reference/glossary.mdx`. Prose sentence groups walked: 5 (opening) plus the table: 27 entries, 2 sentences each on average. Non-technical verbs listed: 6. Rewrites after the walks: 0.

## Subject and verb walk

Opening: Find a term (imperative); Each entry / gives the term, a meaning, other names and a link - ok (an entry is a record of fields); Terms of Infrahub / are described in the Infrahub documentation - ok; A record / is one entry - definition.

Entries (subject, verb): account / is the identity; adapter / is the code; API token / is a secret that an account creates and a script sends; apply / is the stage that writes; checksum / is the digest; destination / is the system that a sync writes to; human-friendly ID / is the identifier; idempotency key / is a value that you send; kept, left out / are records; plan / is the list; Infrahub Sync / calculates and saves the plan; an apply / writes exactly the saved plan; Prefect / is the software; resume / is to apply the rest; Infrahub Sync / resumes by itself; run / is one attempt; a run / creates one plan and applies it at most once; schedule / is a setting that starts a sync; stage / is one step; stored credential / is a name and secret values; a sync configuration / names the credential and never contains a value; Sync API, Sync service / definitions; sync / is the work; the `sync` command / creates a plan and applies it; sync configuration / is the file; you / write the file; validate / is to check; verify / is to run the checks; version / is one revision; web interface / is the application; worker / is the process that runs syncs; each worker / reports; the Health page / shows; withdraw a plan / is to cancel a run. All subjects can perform the verbs.

## Verb walk

writes (a stage writes data), reads, resumes (a schedule: literal), restarts (a schedule), withdraw (a plan; the product's word), reports (a worker). Count: 6 listed, 0 replaced.

## Naturalness read

Read once; the entries are definitions of one or two sentences, as the plan asks.

## Absence questions

- Situation: a reader who meets a product name that the documentation does not use. The opening states this.
- Decisions the reader can make: which term the documentation means for a name in the web interface, the CLI or the API. Missing terms and decisions are TODO comments.
