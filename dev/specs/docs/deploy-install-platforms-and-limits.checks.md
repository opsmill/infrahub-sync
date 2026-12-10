# Checks: Supported platforms and limits

Page: docs/docs/deploy/install/platforms-and-limits.mdx. Old length 80 lines, new length 61 lines. TODO count: 5.

## Subject walk (subject -> verb)

1. You -> check (reader)
2. OpsMill -> publishes (yes)
3. Both platforms -> pass (yes)
4. The release -> publishes (yes)
5. Docker Compose 2.24 or later -> is required (passive; the file requires it; kept)
6. An older Compose -> cannot read (yes)
7. The file -> carries (yes)
8. Docker Desktop -> runs (yes)
9. One Sync API and one worker -> were tested (passive; OpsMill tested; the plan states it so; kept)
10. The pods -> run (yes)
11. These versions -> come from (state)
12. A plan -> lists; applying the plan -> deletes nothing (yes)
13. A node -> stays (state)
14. A sync -> cannot remove (yes)
15. The worker -> logs (yes)
16. A schedule -> writes (yes)
17. Infrahub Sync -> sends no notification (yes)
18. A sync -> stops (yes)

Rewritten: 0.

## Verb walk

1. "stops before it applies anything": literal, from the plan entry.
2. "stays in Infrahub": literal.

Count: 2 listed, 0 replaced.

## Naturalness read

Read once. No finding.

## Mechanical checks

Run once for the group.
