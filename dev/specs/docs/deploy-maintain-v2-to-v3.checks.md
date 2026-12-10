# Checks: Move from V2 to V3

Page: docs/docs/deploy/maintain/v2-to-v3.mdx. Old length 434 lines, new length 183 lines. TODO count: 2.

## Subject walk (subject -> verb)

1. Your team -> runs (reader)
2. `configs convert` -> converts, reports (yes)
3. You -> install, convert, register, read (reader)
4. Nothing that V2 stored -> carries over (state)
5. The V2 documentation -> stays published (state)
6. One command -> read, computed, wrote (V2; yes)
7. A service -> runs (yes)
8. The CLI -> sends (yes)
9. An administrator -> stores (yes)
10. Registering a file -> stores (yes)
11. `plan` -> saves; you -> review; `apply` -> writes (yes)
12. A plan -> lists; applying it -> deletes nothing (yes)
13. An Adapter Manager or an administrator -> installed (yes)
14. A `store` block -> is refused (passive; the command refuses; kept)
15. A sync -> keeps its data (yes)
16. The command -> reads, writes, never prints (yes)
17. `Credentials` -> names (a report section names; yes)
18. The report -> names, lists (yes)
19. V2 -> wrote, let (yes)
20. The first plan -> fails, reads, can propose (a plan fails: the source says "the first V3 plan fails with ..."; kept)
21. An update -> replaces (yes)
22. `--live-schema` -> reads, maps (the command reads; yes)
23. The web interface -> warns (in a TODO comment)
24. `sync` -> asks, refuses (yes)

Rewritten: 0.

## Verb walk

1. "converts": literal (a V2 file becomes a 3.0 file).
2. "carries over": literal.
3. "refuses": the command's own wording in its output.
4. "map": mapping is the vocabulary term.

Count: 4 listed, 0 replaced.

## Naturalness read

Read once. No finding.

## Mechanical checks

Run once for the group.
