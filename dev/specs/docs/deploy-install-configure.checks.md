# Checks: Configure Infrahub Sync (`deploy/install/configure.mdx`)

Prose sentences listed: 129 (code blocks, tables, TODO comments and front matter excluded; the list was generated from the final text and read in full). Subject walk: 129 listed, 6 rewritten. Verb walk: 27 non-technical verbs listed, 3 replaced. Method: I listed each sentence's subject and verb from the final text, then rewrote where the subject could not perform the verb.

## Subject walk

Numbers follow the page order.

- 1-3: "installation" / "starts"; "defaults" / "are suitable"; "passwords" / "are written"; "automatic resume" / "is"; reader / "change"; "database script" / "sets". ok. Draft "a changed password does not reach the role": "reach" was figurative, rewritten to "is not applied to an existing role".
- 4-5: draft 4 "This page covers ..." was layout-referential and was deleted; "Service settings" / "lists". ok.
- 6-8: "Docker Compose" / "reads"; reader / "set"; "key" / "is"; "kubectl command" / "creates". ok.
- 9-20: "three values" / "have"; "Docker Compose" / "does not start"; "it" / "has", "is"; "changing it" / "is not supported"; administrator / "enter"; reader / "keep"; "token" / "reads", "must differ"; "tokens and passwords" / "are not"; administrator / "stores"; "Protect stored credentials and secrets" / "describes". ok.
- 21-28: reader / "set"; "lists" (link, page as subject of `lists`: a page can list); "password" / "must be"; reader / "set", "Handle", "keep", "load"; "the role" / "keeps"; "services" / "cannot connect"; "this release" / "has no tested procedure" (a property). ok.
- 29-37: "section" / "is for" (draft "This section is for Docker Compose": kept, it states scope); "Secret" / "holds"; "Compose" / "stops", "names"; "services" / "use"; "none" / "publishes"; "credential" / "has"; "empty value" / "counts"; reader / "replace". ok.
- 38-49: reader / "run"; "it" / "reads"; "`cli` service" / "keeps", "presents"; "only API token" / "is"; "script" / "gives"; reader / "change"; "password" / "is"; reader / "need"; "variable" / "overrides"; "exported VERSION" / "changes"; reader / "Check". ok.
- 50-57: "account" / "is"; "installation" / "creates"; reader / "change"; "CLI and Sync API" / "refuse", "names" (refusal); "Sync API" / "applies", "removes"; reader / "Edit", "give", "recreate"; "docker compose restart" / "does not apply" (command, can act); "container" / "keeps". ok.
- 58-67: reader / "change", "restart"; "upgrade" / "replaces" (draft "the upgrade replaces", a command's effect; kept); "Sync API" / "stores", "ends", "replaces", "removes"; "no other account" / "changes"; reader / "change"; "sync-api" / "does not start"; "its log" / "names", "never shows". ok.
- 68-77: reader / "Set"; "Compose" / "composes"; "chart" / "creates", "refuses"; "Prefect server" / "does not wait"; "a missing key" / "stops"; "variables" / "are not read". ok.
- 78-85: "team" / "runs"; "store" / "must refuse"; "Infrahub Sync" / "relies" (source wording); "OpsMill" / "tests", "names"; "moving" / "does not copy"; "`runs plan`" / "cannot read"; "Compose" / "creates"; "bundled store" / "receives"; "data" / "stays". ok.
- 86-91: reader / "Turn", "Put", "Use"; "`addressingStyle`" / "is"; "chart" / "refuses"; "object content" / "is sent". ok (draft "crosses the network" was figurative, rewritten).
- 92-95: "job" / "checks", "stops", "creates", "writes", "deletes"; "store" / "answers", "refuses"; "Sync" / "deletes". ok. Draft "A store that refuses the delete stops it too": "it" had no clear antecedent, rewritten to "The job also stops when the store refuses the delete".
- 96-103: "automatic resume" / "is off"; "Sync API" / "checks", "resumes"; reader / "Read", "Set"; "chart" / "has no value"; "worker" / "does not read". ok.
- 104-116: "Service settings" / "lists"; "value" / "stops sync-api"; "message" / "names"; "variable" / "is a line"; "change" / "applies"; "chart" / "sets"... draft "Each value ... sets the variable of the same meaning" kept (a mapping); "helm upgrade" / "replaces" (draft "A change to a value replaces the pods": a change cannot replace pods, rewritten); "chart" / "refuses", "restarts", "has no value"; reader / "Set", "change", "restart"; "container" / "reads". ok.
- 117-121: "sync configuration" / "holds"; "adapter block" / "names"; administrator / "creates"; "value" / "does not go"; "service" / "is recreated"; "Store source credentials" / "describes". ok.
- 122-130: reader / "run"; "docker compose restart" / "does not read"; "pods" / "restart" (none); reader / "restart", "check". Related list: link titles with a description each, no verbs.

## Verb walk (non-technical verbs)

reads, set, keep, change, stores, applies, removes, refuse, recreate, restart, replaces, stops, checks, relies, tests, names, ends, composes, holds, creates, deletes, presents, overrides, receives, resumes, runs, publishes. Replaced: "reach" (to "is applied to"), "crosses" (to "is sent"), "stops it too" (to "The job also stops"). "relies" and "refuse" are the product's wording in the sources (`bootstrap.py` docstrings). "presents" is the term of the Compose file comment for `INFRAHUB_SYNC_API_TOKEN`.

## Naturalness read

Read through once. The tabs repeat a Compose-then-Kubernetes order by design. Sections open with a situation, a rule, a definition and an instruction in turn.
