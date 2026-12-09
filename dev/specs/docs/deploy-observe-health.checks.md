# Checks: Check health

Page: docs/docs/deploy/observe/health.mdx. Prose sentences outside tables and code: 27.

## Subject walk (subject -> verb; can the subject act?)

1. The health check -> reports (yes: a check reports a state)
2. The answer -> is (property)
3. Syncs -> run (yes)
4. the check -> tells (yes)
5. you -> do not inspect (reader)
6. you -> can connect (reader)
7. The check -> reports four components (yes)
8. It -> reports `live_workers` (the check; yes)
9. The check -> does not test (yes)
10. A component, workers (table rows) -> cannot be reached, sent (yes)
11. In the web interface, you -> select (reader)
12. The page -> shows, reads (a page shows; yes, it displays; reads: the interface reads, accepted)
13. You -> send a GET (reader)
14. The reference -> describes (a reference page describes; kept)
15. `get_health()` -> reads (a method reads; yes)
16. The CLI -> has no command (yes)
17. `docker compose ps` -> shows (yes)
18. A restarted worker's record -> stays (yes)
19. A stale record -> does not make (yes)
20. Only `live_workers` below the minimum -> does (a condition; yes)
21. A worker -> is stale (state)
22. You -> point, alert, give (reader)
23. You -> do not use (reader)
24. Every Sync API process -> depends (yes)
25. A restart rule -> would turn (a rule acts on containers; kept)
26. The container health check -> stays (yes)
27. Infrahub Sync -> sends no alert (yes)
28. These times -> were measured (passive, actor is the author of the source; kept)
29. A longer interval -> lengthens (a quantity lengthens a time; kept, literal)
30. Each worker -> sends (yes)
31. The `sync-worker` container -> turns unhealthy (yes)

Rewritten: 0. Sentence 12: "reads the report again" kept; the Health page does request the report (source day-2-operations.mdx:40).

## Verb walk (non-technical verbs and expressions)

1. "answers" (a component answers): literal for a network reply; kept.
2. "turn the outage into a restart": figurative; replaced by "when one component is down, a restart rule would restart all of them" (source compose-deployment.mdx:1426-1432).
3. "goes down" ("go down together"): idiom in the sources; kept, replaced nowhere.
4. "stays in the list" / "stays on `/api/version`": literal.
5. "takes a sync" ("able to take a sync"): the source's phrase; kept.
6. "inspect each container": literal.
7. "point your monitoring at": figurative; replaced by "configure your monitoring to call".
8. "intervals/ delay of your alerts": literal.

Count: 8 expressions listed, 2 replaced (items 2 and 7).

## Naturalness read

Read continuously once. The sections differ in shape (definition, procedure in tabs, tables, rule). No finding.

## Mechanical checks

rumdl: 0 issues. Vale: 1 error (a lowercase product name inside a TODO comment), fixed. `simple|easy|just` grep: 0 matches.
