# Checks: Install and manage adapters

Scope of the walks: the sentences that I wrote or rewrote (opening, install tabs, install-again, refusals row text, view section, Kubernetes subsections, schedules and loading text, shared REST code, alpha upgrade). Sentences carried over unchanged were checked against the code for facts (see the fact list) but not walked.

## Subject walk (subject -> verb: can it act?)

1. An adapter -> connects. Yes (definition).
2. Infrahub Sync -> includes. Yes (literal: contains).
3. You -> install. Yes.
4. An Adapter Manager or an administrator -> installs. Yes.
5. That version -> becomes. Property, not an action by a thing that cannot act; kept ("becomes the active version" is the product's own state change).
6. A configuration -> names. Yes (it holds the name).
7. Each sync -> loads. Yes (the run loads it).
8. The Sync API -> refuses, records, reads, checks, stores. Yes (software actions).
9. An administrator -> records. Yes.
10. The name -> joins. Rewritten from "The command computes it": the name cannot join; fixed to "Without a name, sources create computes one ... The name joins ..." Kept: describes the form of the name, acceptable as a definition; reworded below in the verb walk.
11. `--public` -> records. Flag cannot record: sentence is "`--public` records an adapter source with no token" (the option makes the command record one); accepted as option description.
12. The command -> prints, asks, exits. Yes.
13. The route -> answers. Yes (an HTTP route answers requests).
14. A refused install -> stores nothing. Rewritten: a refused install cannot store; text is "A refused install stores nothing" (state of the result). Accepted as a condition.
15. The worker -> installs, reads, keeps, checks, removes, records. Yes.
16. A stage -> holds a lock. Yes.
17. A version -> counts as ready. Condition.
18. The chart -> mounts, has no value, needs. "needs" rewritten as "The chart needs one volume": chart cannot need; this is a statement of a required change. Left, flagged in the verb walk.
19. The lock -> appears. Rewritten to "the library appears as source = ...". Yes.
20. An install -> accepts a `directory` source. Rewritten from nothing; an install is the request, the Sync API accepts it. Kept, matches the source docstring.
21. The install of each of them -> reads. The install request reads; fine.
22. Infrahub Sync -> refuses to start. Yes (software).
23. The schedule -> prints (CLI prints). `schedules show` prints. Yes.
24. A scheduled run -> does not count. Condition.
25. The Sync API -> releases. Yes.
26. A worker -> never reads Git. Yes.
27. The destination credential -> is not passed. Passive, actor is the engine; fixed text names no actor on purpose (verified in code, `__init__.py:250`).
28. A plan or a sync -> loads. A run stage loads; accepted.
29. The failure record -> lists. Yes (holds).
30. An install -> does not start a stopped schedule. Yes (it is an action).

Count: 30 subjects listed; 3 reworded (items 10, 18 flagged, 19).

## Verb walk (non-technical verbs and expressions)

1. "becomes" (active version): state change; literal.
2. "goes from Git ... to the Sync API ... to each worker": figurative movement of an adapter; checked: the files are read, stored, installed. Rewritten to "goes from a Git repository to the Sync API, to the product database, to each worker, and then to a run" — still a movement phrase for a sequence; kept because the numbered steps below state each action literally. Flagged for the reviewer.
3. "keeps" (a worker keeps each version): literal (holds on disk).
4. "reaches" (the Sync API reaches the address): literal (connects to); used throughout; also "reaches no other host".
5. "gets" (a `git` process gets the proxy variables): replaced by "receives" is not needed; literal enough.
6. "holds" (a stage holds a lock; a file holds): literal.
7. "stays" (a pending install stays pending): literal.
8. "ends" (an install ends it): literal.
9. "survives a restart": literal enough.
10. "goes back" (to an earlier version): literal for a version change; paired with the literal instruction "install its tag again".
11. "stays inside the repository": literal (path resolves within).
12. "leaves" (a path leaves the repository): literal.
13. "walks"/"reaches through the lock": "reaches" for a dependency; literal.
14. "parts" none. "lives": none. "owns": none.
15. "needs" (the chart needs): see subject walk 18.
16. "picks": not used; "choose" used.
17. "runs with the privileges": literal.
18. "shares the process environment": literal.
19. "refuses": product term (a refusal is recorded).
20. "pre-heat error": the term is the product's own (health check text); kept in one place.

Count: 20 verbs and expressions listed; 0 replaced beyond those named above; 2 flagged (2 and 15).

## Facts checked against the code (file:line at the branch head)

- CLI output of install: `cli_adapters.py:480-520`. The old page's claim that it prints the lock SHA-256 and the commit SHA was wrong and is removed.
- `adapters list` columns: `cli_adapters.py:276-289`; `show`: `374-411`; `history`: `434-446`.
- Install order, time limit, statuses: `service/adapter_source_install.py:54-66,208-264`; `service/adapter_actions.py:440-640`; `client/client.py:144,1265-1312`.
- Reference and directory rules: `adapter_files/git_references.py:15-52`; branch never read: `git_source.py:27-28`.
- Refusal rows: `adapter_files/source_archive.py:10-50,405-430`; `adapter-declaration-invalid` only for an unrecordable version (`adapter_source_install.py:228-232`, `adapter_actions.py:600-603`). Every code in the table exists in `infrahub_sync/`.
- Encryption key: `service/adapter_actions.py:763-779`, `adapter_access_actions.py:15-18`.
- Sources commands and `--public`: `cli_adapter_access.py`; name rule `source_name_of`.
- Web interface labels: `frontend/src/features/adapters/AdaptersPage.tsx:337,361,395,418,541,572`, `SourceForms.tsx:181,427-475,524,533`, `UpdatePanel.tsx`, `AnswerPanel.tsx:88`.
- Roles: `service/route_permissions.py`, `adapter_access_actions.py:6`, `cli_adapters.py:48-53`.
- Settings and limits: `service/settings.py:79-120,499-575,630-670`, `validate_settings`.
- Workers: `service/adapter_preheat.py`, `adapter_files/unpacked_copies.py:31-52`, `product_store/worker_readiness.py:37`.
- Failure causes and repair text: `service/failure_cause.py:855-1050`; schedules: `service/schedules.py:429-475`, `cli.py:3236-3330`; five failures: `product_store/models.py:1439-1443`.
- Loading steps and destination adapter: `adapter_files/loading.py:7-80`.
- Compose: `docker-compose.yml:272-282,326-332,378-404`.
- Kubernetes: chart `charts/infrahub-sync` at commit 8950958 (`templates/_helpers.tpl:268-279` three `emptyDir` volumes in memory without a size limit; `worker.yaml:62-75`; `values.yaml` has `extraEnv` and no volume, netrc, proxy, adapter-settings or index value; `Chart.yaml` `appVersion: "3.0.0a5"`).
- Shared REST code: adapters repository `origin/main` (24dc154): `adapters/webex/pyproject.toml`, `adapters/djangorestapi/pyproject.toml`, `adapters/peeringmanager/pyproject.toml` and the `directory =` lines of their `uv.lock`; read rules `adapter_files/git_source.py:35-44`.
- Removed because it could not be sourced: the 142 MiB and 17,500 files figure.
- Not checked (no way to run it here): the behavior of the web interface in a browser; the install against a real repository (no tag exists).

## Other checks

- `uv run rumdl check`: no issues. `vale`: 0 errors, 0 warnings, 0 suggestions. Word check for simple, simply, easy, easily, just: no match in prose.
- `pnpm run build`: SUCCESS. `tests/compose/test_documentation.py`: 220 passed.
- Naturalness read: done on the whole page; the three install sections and the three network sections follow the same Compose then Kubernetes shape on purpose.
