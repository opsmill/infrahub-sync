# Checks: Troubleshoot a deployment

Page: docs/docs/deploy/troubleshoot.mdx. Old length 94 lines, new length 75 lines (tables count one line for each row). TODO count: 2.

## Subject walk (subject -> verb)

1. Infrahub Sync -> does not start (reader's symptom)
2. You -> find, apply (reader)
3. Infrahub Sync -> removes (yes)
4. A message -> can change; a code -> does not (state)
5. Compose -> fails, prints, cannot pull (yes)
6. Another process -> holds (yes)
7. A `VERSION` that you exported -> overrides (a variable takes precedence; kept from the old page)
8. A hung worker -> looks running; its health check -> turns unhealthy (yes)
9. One PostgreSQL service -> holds (yes)
10. A container -> reads (yes)
11. `restart` -> keeps (yes)
12. The CLI -> sends, reads (yes)
13. The `cli` service -> reads, keeps no session (yes)
14. The log of `sync-api` -> names (yes)
15. Infrahub Sync -> refuses (yes)
16. The image -> runs (yes)
17. An administrator or a Credential Manager -> creates (yes)
18. The worker and Infrahub -> run (yes)

Rewritten: 0.

## Verb walk

1. "overrides": literal precedence.
2. "goes down together": literal.
3. "stale" (a worker): the health report's own state name.

Count: 3 listed, 0 replaced.

## Naturalness read

Read once. The tables repeat the "Cause" and "Action" structure by design; no finding.

## Mechanical checks

Run once for the group.
