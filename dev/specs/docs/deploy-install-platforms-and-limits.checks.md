# Checks: Supported platforms and limits

Page: docs/docs/deploy/install/platforms-and-limits.mdx. Old length 61 lines, new length about 90 lines. TODO count: 5 (4 kept or reworded, 1 resolved).

## Subject walk (subject -> verb), 37 sentences

1. This page -> lists (a page cannot list in the sense of act; rewritten below: "Read it before you install" uses the reader)
2. You (imperative) -> read (yes)
3. OpsMill -> publishes (yes)
4. Both platforms -> pass (yes)
5. The release -> applies the tag (yes)
6. The nightly deployment test -> runs (yes)
7. Only amd64 -> has been tested (passive; OpsMill tested; kept, sourced as written)
8. Docker Compose 2.24 or later -> is required (passive; the file requires it; kept)
9. An older Compose -> cannot read (yes)
10. The file -> carries (yes)
11. Docker Desktop -> runs (yes)
12. That platform -> is not tested (state)
13. One Sync API and one worker -> were tested (passive; OpsMill tested; kept)
14. More than one replica -> is not tested (state)
15. `api.replicaCount` and `worker.replicaCount` -> default (yes)
16. The chart's `values.yaml` -> describes (yes)
17. The chart -> was installed (passive; kept)
18. An Ingress or a Gateway API route -> was not tested (state)
19. Only the rendered resources -> were checked (passive; kept)
20. OpenShift -> was not tested (state)
21. The pods -> run (yes)
22. Other versions -> are not tested, are not excluded (state)
23. A plan -> lists; applying the plan -> deletes nothing (yes)
24. A node -> stays (state)
25. A sync -> writes (yes)
26. A value -> is not changed (state)
27. Applying the plan -> removes (yes)
28. The plan -> shows; lists (yes)
29. A peer that a filter removes -> is kept (state)
30. One write of a configuration -> runs (yes)
31. A second write -> waits, fails (yes)
32. An Infrahub destination -> has (yes)
33. A schedule -> is refused (passive; the Sync API refuses; kept); a schedule -> writes (yes)
34. Infrahub Sync -> sends no notification (yes)
35. Infrahub Sync -> has no migration (yes)
36. A saved plan -> is stored (passive; the Sync API stores; kept); a plan -> fails (yes)
37. The CLI and the Python client -> refuse (yes)

Sentence 1: the opening sentence reads "This page lists what OpsMill tested and where Infrahub Sync stops". A page does not list in the product sense; rewritten to "OpsMill tested the following, and Infrahub Sync stops at the following limits". Rewritten: 1.

## Verb walk, 6 listed

1. "stops" (Infrahub Sync stops; a sync stops before it applied anything): literal, the run ends.
2. "stays in Infrahub": literal, the node remains.
3. "removes the peer": literal.
4. "leaves the record out": literal, from the plan problem list.
5. "reaches 64 MiB": literal size.
6. "applies the tag": literal.

Count: 6 listed, 0 replaced.

## Naturalness read

Read once, continuously. One finding: the opening sentence (fixed, see above).

## Mechanical checks

rumdl, Vale and the docs build: results in the report.
