# Checks: overview.mdx (round 2)

## Subject walk (every sentence of the page, 38 sentences and list items; imperative = reader is the subject)

1. A sync configuration — says
2. The mapping — is (the part where you settle)
3. you — settle
4. Two systems — describe
5. A "device" — is a "switch"
6. Each team — defines
7. no ready-made mapping — fits
8. you — need
9. A change of the Infrahub schema — meant (generating again)
10. Version 3 — has (no generation step)
11. Each plan and each sync — reads / builds
12. the destination schema — does not declare (the kind is the object; schema declares)
13. the plan or the sync — stops
14. validate (imperative, reader)
15. A sync configuration — is a YAML or JSON file
16. the source system ... optionally, the order (list items 16a-16e: noun phrases that complete "describes")
17. The destination — is
18. The other pages of this section — describe
19. [Write to Peering Manager] — lists (a page lists)
20. You — register
21. every later sync — uses
22. A change to the file — has no effect
23. The Configurations page — lists
24. Each registration — creates
25. a version — never changes
26. A plan or a sync — names
27. a schedule — names
28. you — can trace
29. register (imperative, reader)
30. Infrahub Sync — computes
31. a kind that another kind refers to — is written
32. Set `order` (imperative, reader)
33. See (imperative)
34. The pages — follow
35. Each step — needs
36. list items 1-5 (imperative: Prepare, Write, Map, Register, Update)
37. If you sync ... Map NetBox and Nautobot data — shows (a page shows worked mappings)
38. create a plan; see (imperative) / The Schema mapping reference — lists / the Sync configuration reference — lists / The settings of each source — are on its page

Count: 38 listed. Rewritten: 2 ("the plan stops" became "the plan or the sync stops", because a plan never writes; "A plan names the version it is created from" became "A plan or a sync names the version it runs", because `sync` also takes `--version`). A page that lists or shows (19, 37, 38) stays: a page can show or list its own content, and none claims an outcome. No subject that cannot act was left.

## Verb walk (non-technical verbs and expressions)

1. "settle the differences" — literal (resolve a difference in how two systems name data); kept.
2. "fits" — literal (matches the data of every team); kept.
3. "reads the schema" — literal (the worker reads it through the schema accessor); kept.
4. "builds the models of that run" — literal (`type(...)` classes built in memory, `runtime_schema/models.py`); kept.
5. "stops with an error" — literal; kept.
6. "declare" — Infrahub schema term; kept.
7. "follow the order of the work" — literal (come in this order); kept.
8. "trace each sync to" — literal (find the origin); kept.
9. "refers to" — the YAML key `reference`; kept.
10. "has no effect" — literal; kept.
11. "holds" (heading and list lead) — first meaning is "contains"; a file contains these items; kept.
12. "uses the registered copy" — literal; kept.

Count: 12 listed, 0 replaced.

## Other passes

- Naturalness: read through as one page; the five sections open with different constructions (definition, situation, definition list, behavior, instruction).
- Words check (`simple`, `simply`, `easy`, `easily`, `just`): none in the page.
