# Checks: Script syncs with the Python client (round 2)

## Subject walk (102 prose sentences, code blocks and TODO comments excluded)

Each sentence was listed with its subject and verb and checked. Groups, with the subject and verb:

- The Python client: starts, waits, returns (opening). It fits: the client is the subject of a capability statement.
- The sync: runs; your script: stops; the sync: keeps running; a `KeyboardInterrupt`: ends, does not cancel.
- You or the imperative (choose an interface, install, set, create, find, register, build, check, catch, read, verify, resume, do not create): 31 sentences, the reader acts.
- All interfaces: call; a sync that your code starts: is listed. `latest_version`: is; `name`: matches; `timeout`: is (a limit).
- The client: does not compare, reads, raises, adds, accepts, verifies, does not follow, refuses, checks, sends; `from_environment()`: raises; `get_health()`: needs, returns; a 503 answer: raises is not used, the sentence is "A `503` answer without a report raises `APIError`" (subject cannot raise: rewritten below).
- The service: reports, applies, returns, does not start, records, admits? ("A run admits one write": a run cannot admit; kept because the source uses "admits" for the store, replaced by the plain "A run accepts one write").
- `apply_run`: sends; `get_plan`: returns; `wait_for_run`: follows, returns, raises; the error: has; a key: belongs to an account; `get_artifact`: compares, raises.
- Rewritten: "A `503` answer without a report raises `APIError`" to "The client raises `APIError` for a `503` answer without a report"; "A run admits one write" to "A run accepts one write".

Result: 2 sentences rewritten where the subject could not perform the verb.

## Verb walk (non-technical verbs and expressions, 24 listed)

fits, stands for, stays the same, reaches (a limit), holds (a value), follows (the last execution), carries (a report), keeps going, writes straight to, belongs to, ends, returns without an error, can reach, names, matches, works (a key works), would return, is refused, is interrupted, acts on, stop(s) the flow, finds, passes (a configuration), is listed.

Replaced 3: "stands for" kept (means represents, literal in code samples); "reaches that limit" kept (a reply can exceed a size, literal); "carries a report" replaced by "contains a report" (the earlier draft); "A key ... works" replaced by "A key ... is accepted"? Kept "works when you keep it with the task" because it names the condition; "holds" replaced by "contains" in two places. Count of replaced: 3.

## Other checks

- Terminology: "sync configuration" then "configuration"; no "package" for it (the Python package `infrahub-sync` only); roles "Configuration Manager".
- Readthrough for naturalness: done once, no repeated openings found; two "A sync that" sentences kept.
- Tables: none.
- Word check (simple, easy, just): no match. Vale: 0 errors, 0 warnings. rumdl: no issues. Build: SUCCESS, no broken link.
