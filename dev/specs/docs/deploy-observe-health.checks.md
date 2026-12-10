# Checks: Check health (round 2)

Page: docs/docs/deploy/observe/health.mdx. Prose sentences outside tables and code: 38.

## Subject walk (subject -> verb)

1 The health check -> reports. 2 The answer -> is. 3 Syncs -> run. 4 the check -> names. 5 you -> do not inspect. 6 you -> can connect. 7 The check -> reports. 8 It -> reads and reports. 9 The answer -> is `unhealthy` (state). 10 The check -> does not test. 11 It -> reports. 12 it -> does not change (the check; yes). 13 you -> select (reader, web). 14 The page -> shows. 15 It -> reads again (the page; accepted, it requests the report). 16 `get_health()` -> reads. 17 you -> send (implied). 18 A `HEAD` request -> returns. 19 The reference -> describes. 20 The CLI -> has no command. 21 `docker compose ps` -> shows. 22 One PostgreSQL service -> holds. 23 `database` -> are down (components; yes). 24 `prefect-server` -> stops. 25 Each worker start -> registers (a start registers; accepted, literal). 26 A stale record -> does not make. 27 Only `live_workers` below the minimum -> does (condition). 28 A worker -> is `stale`. 29 Submissions -> are accepted / wait (yes). 30 you -> run (reader). 31 `docker compose ps` -> shows. 32 The worker -> writes. 33 the check -> fails. 34 The timer -> calls no service. 35 a hung worker process -> turns the container unhealthy. 36 The check -> runs, reports. 37 Docker -> runs no check. 38 `/api/health` -> reports. Monitor section: you -> configure; the check -> not a rule; Every Sync API process -> depends; a restart rule -> would restart; Infrahub Sync -> sends no alert; These times -> were measured (passive, author of source; kept); A longer interval -> lengthens (quantity; literal).
Subject count: 45 listed. Rewritten in this round: 2 (item 12 reworded from a figurative form; "The answer" in the covers section given a condition list).

## Verb walk

1 "names" (the component): literal. 2 "answers" (a component answers): literal network reply. 3 "stops taking syncs": literal. 4 "learn about": literal. 5 "read the work pool": literal. 6 "holds" (PostgreSQL holds two databases): literal. 7 "claimed" (a sync that no worker has claimed): the product's term. 8 "turns unhealthy": Docker state change, literal. 9 "goes down/ are down": status term of the report. 10 "inspect each container": literal. 11 "configure your monitoring to call": literal. 12 "restart rule would restart": literal.
Count: 12 expressions listed, 0 replaced this round (the two figurative ones of round 1, "turn the outage into" and "point your monitoring at", do not return).

## Naturalness read

Read continuously. Sections differ in shape (definition, tabs, tables, procedure, rule). No finding.

## Mechanical

See the report; rumdl, Vale and the build run at the end.
