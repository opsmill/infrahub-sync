# Checks: Call the Sync HTTP API

Page: `docs/docs/automate/http-api.mdx`. Sentence groups walked: 28. Non-technical verbs listed: 12. Rewrites after the walks: 3.

## Subject and verb walk

1. (rewritten) "The Sync HTTP API lets another system start a sync" had the product as subject with the verb "lets" (a tell in actors-and-causality). Now: A change-management tool, a CI pipeline or a service ... can start a sync ... by sending requests (reader-side actor).
2. The routes / are under `/api`; they / are the same routes; A sync that you start / is listed - ok
3. Choose the HTTP API (imperative); the Python client / adds typed results and waiting - ok
4. The service / publishes docs; Open /api/docs, select Authorize (imperatives)
5. This page / follows one sync - layout-referential ("this page follows"); kept as the one orientation line; flagged for the reviewer
6. Every request / sends a header (a request carries a header); A script / uses a token; A person / gets a session token - ok
7. The account behind the token / decides what the request can do - an account decides? Source says it determines permissions; kept as a property. Every account except worker / can plan... - ok
8. A token on a command line / is visible (state) - ok
9. Put the header ... (imperative); The examples / use `$SYNC_URL` (examples use a variable: kept, code convention)
10. A Compose installation / publishes port 8001; A service started from source / listens on 8000 - ok
11. GET /api/health / needs no token; It / answers 200, 503 - ok
12. List..., A run / names a configuration - ok (a run record names its configuration)
13. A plan / lists; Create one (imperative); The service / answers 202 and returns the run_id, which / identifies - ok
14. `branch` and `confirm_writes` / are accepted; Read (imperative) x3
15. Verify / runs every check, writes nothing - ok (stage)
16. Apply the plan (imperative); confirm_writes / must be true; the request / must also carry -> "carry" appears in the page text ("must also carry"); kept, the HTTP reference says "hold"; flagged
17. Without it the service / answers 409 - ok
18. To create and apply... send (imperative); A one-step sync that stops / ends with the phase planned; Apply it once (imperative)
19. Every request that changes something / needs a header; Sign-in ... / do not - ok
20. When an answer is lost, send the exact same request (imperative)
21. (list) The service / returns, does not make the change; The same key with another body / returns 409 (a request with a key; kept); Do not change; Use a new key; The same key while / returns; After a restart, a retry / can answer, runs - ok
22. A retry ... / finds the same flow run (a retry request resolves to the same run; kept, source: "find the same Prefect flow run")
23. The first confirmed apply / uses the only write; To write again, create and review (imperative); A one-step sync that stops / does not use the write - ok
24. another request / is refused; A request / stays unresolved until the service has stored a response; If your process stops...; that run / cannot accept another stage; Create a new plan (imperative) - ok
25. A sync whose apply was interrupted / is not covered here - layout-referential; kept
26. Every error answer / has a code and a status; Branch on the code (imperative)
27. (list) It stores, replays, checks, records, does not retry - ok (Infrahub Sync is the actor; "It" refers to Infrahub Sync, named in the heading)
28. (next steps) link texts name their targets

## Verb walk

follow (a sync to its end), lists (what a plan lists), find (the same flow run: kept from the source), stays unresolved, blocks (removed from text), publishes, hold/carry, replays (a stored answer: kept, technical), "does not retry a write by itself", "is refused", "stops" (process). Replaced: "can block the next stage" (removed, unsourced), "lets" (item 1), "Create API tokens" link text (replaced by the reference link). Count: 12 listed, 3 replaced.

## Naturalness read

Read once. Sections open with a definition, a rule, a procedure, a state. The imperative is frequent because the page is a procedure; each `##` states its purpose.

## Absence questions

- Situation named: a CI step or a service in another language starts a sync and retries after a lost answer.
- The reader can decide: HTTP or Python; whether a retry is safe; why a second apply is refused.
