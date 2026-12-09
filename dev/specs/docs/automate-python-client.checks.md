# Checks: Script syncs with the Python client

Page: `docs/docs/automate/python-client.mdx`. Sentence groups walked: 28 (each group is a numbered line below, some with several sentences). Non-technical verbs listed: 14. Rewrites made after the walks: 2 (item 17, and "carry").

## Subject and verb walk (prose sentences, in page order)

1. The Python client / starts, waits, returns (a client sends requests that do these; "starts" is by request) - kept
2. Use it when Python code has to act (imperative, reader) / use
3. The sync / runs (on the service; a sync is a run of work) - ok
4. your script / stops; the sync / keeps running - ok
5. A KeyboardInterrupt / ends the wait (source: "stops the wait") - kept
6. (list) To start... use the CLI (reader imperative) x3
7. All of them / call the same routes - ok (interfaces send requests)
8. a sync that your code starts / is listed - ok
9. The client / is part of the package; The base installation / includes the client and HTTPX; FastAPI... / are optional dependencies; the client / does not need them - ok
10. You / need the address and a token; Set / create (imperatives)
11. To pass... call SyncClient(...) (imperative)
12. The client / adds `/api`; accepts; It / verifies; refuses - ok
13. Use HTTPS (imperative); HTTP / does not encrypt the token - ok
14. the client / reads `GET /api/version`; raises CompatibilityError - ok; The client / does this before it sends the token - ok
15. `get_health()` / needs no token; It / returns a report; read `health.status` (imperative) - ok
16. A sync that writes to Infrahub / has two stages; A plan / lists; an apply / writes - ok (a plan is a list)
17. (rewritten) "This example creates a plan..." had a subject that cannot act; now: To create..., run this code (reader imperative)
18. `config_id` and `registry_version` / identify; `list_configs()` ... / return them; `branch` / is the branch - ok
19. `apply_run` / sends the checksum; so the service / applies only that plan - ok
20. the apply request / must also carry; ... confirmation - ok
21. A one-step sync that stops / ends with the phase `planned`; You / can then apply - ok
22. Every method / takes a key; call the method again (imperative); The service / returns, does not start - ok; Use a new key (imperative)
23. `wait_for_run` / follows; It / ends in one of three ways - ok
24. (list) It / returns; raises x2; The error / has fields; The run / keeps going - ok
25. Catch SyncClientError (imperative); The narrower types / cover - ok (a type covers cases)
26. (list) `verify_run` / runs; `resume_run` / applies; `cancel_run` / cancels or withdraws; `create_schedule`... / manage - methods do these by call; kept
27. (list) The client / checks; The service / records; `get_artifact` / compares - ok
28. (next steps) reference / lists; page / shows - "page shows" is layout-referential in the failure-modes list; kept in the Next steps links where the link text names the target

Note on 17: rewritten after the walk.

## Verb walk (non-technical verbs and expressions)

act on (outcome), stops (a flow), waits, keeps running, ends (a wait), carry (a confirmation), follows (an execution), reaches/ends in (three ways), finds nothing; "Choose an interface", "does this before it sends": literal. "keeps going": literal (the run continues on the service). "carry" (confirm_left_out): replaced by "contain". Count: 14 listed, 1 replaced.

## Naturalness read

Read through once. Sections open with different constructions (a definition, a choice list, a procedure, a rule). No repeated "you".

## Absence questions

- Situation named: an orchestrator task that stops the flow when the plan leaves out records.
- Every `##` opener says what the section is for: yes.
- The reader can decide which interface to use, and what to catch: yes.
