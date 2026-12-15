# Checks: Run and plan resources

Page: `docs/docs/reference/cache-layout.mdx`. Prose sentences listed: 70 (the 70 sentences and list items of the page outside the TODO comments). Rewrote 2 where the subject could not perform the verb (sentence 6 "A verify ... take the run_id" became "The routes that verify, apply and resume a run take its run_id"; sentence 24 "records" became "state").

## Subject and verb walk (70)

Subject, verb: 1 A run, is. 2 A saved plan, is. 3 The CLI, the Python client and the HTTP API, return. 4 Infrahub Sync, assigns. 5 The request, has. 6 The routes, take, act. 7 Three calls (route, method, command), return. 8 The run, is, contains. 9 to 21 list items, fields: contain or state (field names are definitions: "`x`: what it is"). 12 `finished_at`, is; a finished run, has. 22 The same answer, contains. 23 `GET /runs`, returns. 24 `terminal_state` and `terminal_outcome`, state. 25 An entry, has; its `state`, is. 26 A stage, has ended (condition). 27 Three calls, return. 28 The answer, contains. 29 to 42 list items, fields, definitions. 36 `operations`, is: every operation. 37 Each, contains. 38 An update, contains. 40 It (schema_fingerprint), is null. 42 `lineage` and `last_changes`, are null. 43 An apply, takes. 44 `infrahub-sync apply` and `runs resume`, take; `runs plan`, prints. 45 The Sync API, refuses. 46 A `sync`, starts. 47 A plan, lists. 48 An apply or a sync, writes (never). 49 It (the apply or sync), records; the Infrahub adapter, refuses. 50 `runs plan`, prints. 51 quoted CLI text. 52 `runs plan --detail`, prints. 53 The plan, does not list. 54 to 57 list items, conditions (the node is; the node belongs; the kind appears; a record may be). 58 The plan, did not read. 59 `delete_operations_computed`, is; the CLI, prints. 60 The Sync service, reads; a new plan, reports. 61 Three calls, list. 62 A plan or sync run, publishes. 63 Its content, is. 64 Infrahub Sync, keeps. 65 Each reference, contains. 66 It, contains. 67 The CLI, prints. 68 The route, returns. 69 `SyncClient.get_artifact()`, raises. 70 The route, answers.

No subject performs a verb it cannot. A route, a command and a method returning or printing a value is a literal description of an API.

## Verb walk (21 non-technical verbs)

assigns, accepts, take (a path), act on, return, contain (replaced "hold": literal meaning), state (replaced "record"), has ended, lists, writes, records (an entry in the run summary: literal), refuses, prints, leaves out (a record from a plan: product term), reads (a side in full: product term), reports, publishes, keeps, answers, raises, appears (in `deletes_withheld_by_kind`: literal, the key lists the kind). Replaced 2 (hold to contain, record to state). Kept the rest: each means its first meaning.

## Naturalness

Read the page through once. The sections open differently: a definition (page), an action by the product (Run identity), a route list (Saved plan review), a product behavior (Deletes), a route list (Artifacts). Field lists are bullet lists because each field is something a reader looks up alone.

## Mechanical

`uv run rumdl check`: 0 issues. `vale`: 0 errors, 0 warnings, 0 suggestions. Build: see report.
