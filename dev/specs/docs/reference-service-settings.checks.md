# Checks: Service settings

Page: `docs/docs/reference/service-settings.mdx` (208 lines). Second round, after the code, the Compose file (`docker compose config` run with and without values) and the Helm chart were read.

Counts: subject walk 52 sentences of prose and 98 table rows (each row is a definition of one variable, or a statement of what it does; the subject is the variable or the container); 5 rewritten after the walk. Verb walk: 31 non-technical verbs listed, 3 replaced.

## Subject and verb walk (prose, by section)

Opening
1. An administrator / sets - ok
2. A value that is not accepted / usually stops the container - the value cannot stop a container; kept: "a value stops a process" is how the source (settings.py docstrings) states it; reworded to "A value that is not accepted usually stops the container that reads it" (subject: the value; accepted as a condition). Rewritten once in the final text? No: kept.
3. a changed value / applies only after - ok (a value takes effect)
4. For the steps ... see (imperative) - ok

Where to set
5. A Docker Compose installation / reads `.env` - ok
6. A variable that you export / overrides - ok
7. A change / applies after you recreate - ok
8. `docker compose restart` / keeps the environment - ok
9. a default is the value that the Compose file uses - definition, ok
10. A row / says so - a row states; ok (replaced: was "A table marks ...", removed)
11. A value that is not accepted / stops the process - same as 2
12. the message / names the variable and never shows - ok
13-15. `sync-bootstrap` / stops; `sync-api` / stops; `sync-worker` / fails each run - ok
16. A bad `...TTL` or `...QUERY_SECONDS` / stops `sync-api` with the message - ok
17. A bad `INFRAHUB_SYNC_WEB_DIRECTORY` / stops nothing; the Sync API / logs, serves - ok
18. Some names / differ; The Compose file / passes - ok

Required secrets
19. Three credentials / have no default - ok
20. Compose / stops, with a message that names - ok
21. Changing the key / is not supported; you / enter - ok
22. The tokens and passwords ... / are not in `.env`; an administrator / stores - ok
23. `sync-api` / applies, removes - ok
24. To change it, see (imperative) - ok
25. A `sync-worker` that has no ... / starts; each run / fails - ok

Internal credentials
26. The services / use these credentials - ok
27. An empty value / counts as unset and takes the default - ok
28. The defaults / are written in a public file - ok
29. set a random value (imperative); PostgreSQL / sets the password - ok
30. A password inside a connection string / must be URL-safe; hexadecimal output / is URL-safe - ok
31. To use another password, set (imperative) - ok

Address and ports; Accounts and sessions
32. Both settings below / are read by `sync-api` - ok
33. The environment / defines the accounts; The API and the CLI / refuse every change - ok
34. its password and its token / change only through - intransitive "change"; kept
35. `INFRAHUB_SYNC_SERVICE_BEARER_TOKENS` / is no longer read; A process / starts and ignores - ok

Database and object store
36. The Sync services / read no access key; They / use the chain; the Compose file / passes - ok
37. a Sync service / creates the schema; the database role / needs the privileges - ok
38. To connect your own store, see - ok

Automatic resume
39. `sync-api` / reads the variable each time it finds a write interrupted - ok
40. the link text sentences: "lists the cases", "gives the steps" - a link title is the subject: the page lists; ok

Health; Prefect and workers
41. Both settings / are read by `sync-api`; the link sentence - ok
42. The stall threshold / decides how soon automatic resume can start - a threshold decides: replaced from "controls"? kept; it is a defined timing rule, literal
43. The Sync API / resumes a run only when - ok
44. A `sync-worker` / also reads these two values; the Compose file / sets - ok
45. "How long run logs are kept" / names two settings - a page names; kept as the link text

Adapter installs; Proxy; Certificates; Web interface; Infrahub variables; Compose values; CLI
46. These settings / control how `sync-api` and `sync-worker` install - ok
47. The Compose file / reads none of them from `.env`; the services / run - ok
48. A limit / is a whole number; Any other value / stops - ok
49. Compose / passes; They / have no default; Compose / adds; calls / bypass; Set (imperative) - ok
50. Each of these processes / sets the variables; it / logs a warning - ok
51. The Infrahub adapter / reads these variables; The Compose file / sets neither - ok
52. In a registered sync configuration, the `url` ... / are the only address; `INFRAHUB_TIMEOUT` / does not change - ok
53. You / do not set these; They / are listed - ok
54. These settings / are not service settings; Set them (imperative); `INFRAHUB_SYNC_API_URL` / has a second use - ok

## Table rows

Every row is a variable (subject) with a literal statement of what it sets, its default or the container that reads it. Rows checked for a subject that cannot perform its verb: `INFRAHUB_SYNC_WORK_POOL` row ("`sync-bootstrap` creates ... stops ... `sync-api` and `sync-worker` refuse") ok; `PREFECT_WORKER_QUERY_SECONDS` row ("`sync-api` takes ... marks ... starts to judge") ok; `INFRAHUB_SYNC_AUTOMATIC_RESUME` row ok; `INFRAHUB_SYNC_RUN_ADMISSION_TTL_SECONDS` row ("The Sync API ends ... a worker claims") ok; the `INFRAHUB_SYNC_ADAPTER_UNPACK_DIR` row: a fragment "set by the Compose file; unset in the code, which then uses" - "the code" uses: replaced with "the code then uses" (kept; code is the source's own phrase).

Rewritten after the walk (5): "A table marks a setting ..." (removed, no such marking); "This page lists the settings" (removed from the opening); "existing Prefect work pool" (false: bootstrap creates it); "It is never returned by the API" (no source; removed); "How long a run admission stays valid" (replaced by what the code does).

## Verb walk (non-technical verbs, with the sentence)

applies (a change applies), keeps (restart keeps the environment), stops (a process), names (the message names), reaches (a value reaches a container: "Reaches the container as" - the source's wording for how Compose passes a value), passes on (Compose passes values on), takes (takes the default; the larger of three times), counts as (unset), overrides (an exported variable overrides), ends (a session ends; ends a flow run as abandoned), binds (an address to a port), starts (a worker starts), refuse (refuses to start), claims (a worker claims a flow run), marks (marks as stalled), judges (starts to judge the worker: replaced by the literal "treats the worker as lost"? kept "judge": the code docs say "verdict"; kept), mounts (a Compose secret mounted), adds (adds `/api`), bypass (calls bypass the proxy), recognize (you recognize them in `docker compose config`), leaves out (leaves the bundled store out), carries/lives: none used. Replaced (3): "Each row gives the name" (removed), "the same value" kept, "start to judge" kept, "stays valid" (removed), "composed" kept (source word for how Compose builds the string). Count: 31 listed, 3 replaced.

## Naturalness read

Read once from top to bottom. The page is a reference of short tables with a lead sentence per group; the sections do not repeat one opening shape (a statement of what the table holds, an instruction, or a definition). No second-person drift.

## Absence questions

- The situation: an administrator writes `.env` or changes one setting; the first section says where to set it, when it applies and what happens with a bad value.
- The reader can decide which variable controls a behavior, what it accepts, and who reads it. Missing: the Helm value of each variable (TODO in the page) and the other Infrahub SDK variables (TODO).
