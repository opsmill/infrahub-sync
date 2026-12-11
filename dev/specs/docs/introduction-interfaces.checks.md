# Checks: Ways to work with Infrahub Sync (`docs/docs/introduction/interfaces.mdx`)

Round 2 (page-introduction-interfaces), all prose of the final page. Subject | verb.

## Subject walk

1. Infrahub Sync | has four interfaces (state)
2. All four | call (a request to the Sync API)
3. a sync that one of them starts | is listed (state)
4. you | do not have to choose
5. (imperative) you | choose, for each person and tool, by what starts the work (rewritten: was "who or what starts the work decides")
6. Each person and each script | acts as an account (role term, accounts.mdx)
7. A person | signs in
8. a script | presents a token
9. The Sync API | records
10. what an account can do | depends on its roles (state)
11. Web interface: (imperative) you | use
12. The web interface | has pages (state)
13. you | register, start, verify, apply, resume, cancel, withdraw, manage
14. Some pages and actions | require a role (property; checked in web-interface.mdx "What each account sees")
15. you | may not see
16. CLI: (imperative) you | use
17. Some commands | accept `--json` (cli.mdx: 20 options)
18. a script | does not parse
19. The CLI | has command groups (cli.mdx headings: login, logout, password, plan, sync, apply, verify, whoami, events, configs, runs, schedules, demo, tokens, accounts, credentials, adapters)
20. Two commands | have no counterpart (rewritten: was "run on your computer and call no Sync API request"; both false, `configs convert` reads adapter declarations from the Sync API and `demo prepare` registers a configuration through it)
21. `configs convert` | reads, writes
22. `demo prepare` | prepares
23. Python client: (imperative) you | use
24. `SyncClient` | sends, returns
25. It | registers, starts, verifies, applies, resumes, cancels, reads, manages
26. It | has no method (state; checked: no client method for `POST /schedules/next-starts`)
27. It | does not load, run
28. HTTP API: (imperative) you | use
29. The CLI, the web interface and the Python client | are clients (state)
30. The web interface, the CLI and the Python client | send requests (rewritten: was "goes through a request")
31. your own software | can send
32. [Reference] (each of 4) the page | describes / lists (4 sentences: describes each page; lists every command; lists the methods; lists the routes)
33. [Reference] Script syncs page | gives the order of calls
34. [Reference] Call the Sync HTTP API page | shows (rewritten: was "starts a sync"; a page does not start a sync)
35. The table | has no HTTP API column (state)
36. the HTTP API | serves every task
37. only the CLI | offers
38. Where to go next: (imperative) you | read (4 bullets)
39. Table cells | state Yes or No (13 rows)

Count: 39 sentences or clauses listed; 4 rewritten in this round (items 5, 20, 30, 34); 0 flagged and kept.

## Verb walk

1. "starts the work": literal.
2. "acts as an account": literal term of the accounts page.
3. "presents a token": literal; the request carries the token.
4. "depends on its roles": state.
5. "withdraw a plan": the product's term (cancel of a finished plan, RunActions.tsx:527).
6. "shows how to start": literal.
7. "send requests": literal.
8. "serves every task": the API answers requests for the task; literal.
9. "offers": literal.
10. "has pages", "has command groups": state.
11. "parse text": literal.

Count: 11 listed; 0 flagged; 1 replaced earlier in the round ("goes through").
