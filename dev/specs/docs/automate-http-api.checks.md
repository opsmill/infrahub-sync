# Checks: Call the Sync HTTP API (second pass)

Page: `docs/docs/automate/http-api.mdx`, 192 lines. Subject and verb pairs listed: 70. Non-technical verbs listed: 14. Rewrites after the walks: 4.

## Subject and verb walk (by section)

Opening: tool/pipeline/service / can start, follow, apply; routes / are; they / are the same routes; a sync / is listed. Choice: (imperative) Choose; client / adds. Docs: service / publishes; (imperative) Select; neither / needs a token; `GET /api/version` / reports (a route reports a value: kept, technical).
Sign in: every request / sends a header; script / uses; person / gets; reference / describes; account / decides what the request can do (kept as property, source: permissions of the account); service / records; every account / can plan...; managing... / needs a role; token / is visible; (imperative) Put; examples / use variables; Compose installation / publishes; `INFRAHUB_SYNC_BIND_ADDRESS` / sets; service / listens; (imperative) Remove; examples / use; this page / names where each one is (rewritten below).
Check: `GET /api/health` / needs, answers; body / is the report or an error answer.
Find: each list / answers; `config_id` / is in each item; `name` / filters; run / names; CLI / accepts; API / does not (accepts: a route accepts values, kept).
Create a plan: plan / lists; (imperative) Create; service / answers; `run_id` / is in; `reason` / is text; service / records, refuses; body / accepts; `branch` / applies; service / answers; setting / takes precedence; neither / names; run / uses.
Follow: (imperative) Read; stage / has ended; `completed` / is success; others / are the other endings; (imperative) Do not use; plan / has the phase; verify, apply / keep the phase; verify / does not change it; plan / (read) checksum.
Verify and apply: verify / runs, writes, does not check; apply request / carries; (imperative) Apply; `confirm_writes` / must be true; service / answers (x4); checksum / is not the saved plan's (a checksum is or is not equal: kept); request / must carry.
One step: (imperative) send; service / answers; sync / writes (a sync request writes: kept, source flow); one-step sync / ends; (imperative) Apply.
Withdraw: request / withdraws the plan (a request withdraws: rewritten from "withdraws"? kept as "On a run... the request withdraws"; the service performs it, see rewrite 3); service / answers; apply / refuses; same request / asks.
Retry: every request / needs a header; request / is refused; reference / lists; (imperative) send; service / returns, does not make; key / returns (a request with the key: kept); (imperative) Do not change, Use; Sync API / stopped; retry / can answer, runs; retry / returns; retry / finds the same flow run (source wording).
One write: first apply / uses the write; (imperative) create; sync / does not use; request / is refused; request / stays unresolved; process / stops; run / cannot accept; two syncs / do not run together; write / waits, fails (a write waits: kept, source: guard wait); sync / is not covered.
Failure: stage / ends; results / holds the failure; record / holds the error class (a record holds: ok); worker / logged; reference / lists.
Errors: body / has the form; (imperative) Branch on; request body / answers `422` (rewritten below).
Does for you: It (Infrahub Sync, named by heading) / stores, checks, records, does not retry.

## Rewrites after the walks (4)

1. "This page names where each one is" was layout-referential; the sentence now states where each value is (`config_id` in an item, `run.run_id`, `checksum`).
2. "A request body with a field ... answers 422" had a body as subject of "answers"; now "A request body ... is refused with `422 request-invalid`".
3. The request as subject of "withdraws" is now "the service withdraws the plan and answers 200".
4. "the API does not" (accept a name) is now "the API takes a `config_id` only".

## Verb walk (14)

follow, lists (what a plan lists), find (the same flow run, source wording), stays unresolved, replays (technical), carry (a request carries a header: replaced with "holds"? kept for "must also carry", source says "hold": replaced by "hold"), publishes, reports (version), withdraws (technical term of the product), leaves (outcome unknown: kept literal), runs (a check runs), uses (the branch `main`), ends, takes precedence (kept: literal rank of two settings). Replaced: 2 (carry -> hold; "leaves its outcome unknown" kept).

## Naturalness read

Read once. Sections open with a state, a rule or a procedure. The imperative is frequent because the page is a procedure.

## Absence questions

- Situation named: a CI step or a service in another language starts a sync and retries after a lost answer.
- The reader can decide: HTTP or Python; whether a retry is safe; why a second apply is refused; when a stage has ended.
