# Checks: Write a sync configuration

Page: docs/docs/mapping/write-a-configuration.mdx. Prose sentences outside code and tables: 38 listed below.

## Subject walk (subject -> verb, can the subject perform it)

1. A sync configuration -> is (definition)
2. [the file] -> names (a file names systems; kept, the source says "describes ... names")
3. You -> write, register (reader)
4. every later sync -> reads (yes)
5. A V2 `config.yml` file -> does not work (yes)
6. convert it -> imperative (reader)
7. start -> imperative
8. choose, store, prepare -> imperatives
9. Registering a sync configuration -> loads no schema (an act of registering does not load; rewritten, rewrite 1)
10. This sync configuration -> maps (a configuration maps; kept, the mapping is part of the file)
11. [Prepare the Infrahub schema] -> holds (page; link text)
12. The Nautobot adapter -> needs (yes)
13. The repository -> holds (yes)
14. The sections -> describe (page parts; kept)
15. The file -> has (property)
16. A top-level `credentials` key -> is refused (passive; Infrahub Sync refuses; kept)
17. The `configuration` key -> holds (property)
18. It -> holds no token (property)
19. [Sync instance configuration] -> lists (page)
20. `source` and `destination` -> each name (blocks; property)
21. `name` -> selects (a key selects an adapter; kept, source says "selects the adapter")
22. A destination -> is (definition)
23. A source -> is (definition)
24. Registration -> refuses (the registration step; kept)
25. `url` -> is (definition)
26. the worker -> runs; `localhost` -> is (yes)
27. declare -> imperative
28. Environment variables -> do not replace (yes)
29. To change ... register -> imperative
30. `credential` -> names (key; kept)
31. `settings` -> holds (property)
32. The adapter page -> lists (page)
33. Each block -> names (property)
34. A Credential Manager or an administrator -> creates (yes)
35. the file -> never holds (property)
36. registration -> refuses (as 24)
37. A block whose method needs no credential -> names none (yes)
38. [Store source credentials] -> describes (page)
39. Infrahub Sync -> writes (yes)
40. `TestingSite` nodes -> are written (passive, Infrahub Sync writes; yes)
41. Add -> imperative
42. Every kind -> needs (property)
43. [Automatic write order] -> describes (page)
44. A plan -> lists (yes)
45. Applying a plan -> writes, never applies (act; "applying writes" is the source phrase; kept)
46. The plan -> lists (yes)
47. [Deletes in a plan] -> describes (page)
48. The optional `diffsync_flags` list -> changes (a list cannot change; rewritten, rewrite 2)
49. `SKIP_UNMATCHED_SRC` -> removes (a flag removes the creates; kept, the reference says "removes creates")
50. a sync -> updates (yes)
51. `SKIP_UNMATCHED_DST` -> is (state)
52. no flag -> makes (a flag cannot make an apply delete; kept as negation of effect)
53. The destination schema -> decides (a schema cannot decide; rewritten, rewrite 3)
54. a sync configuration -> registers (yes)
55. Identifiers -> must stay (requirement)
56. Two source records -> give (yes)
57. The plan -> lists, leaves (yes)
58. a `DcimDevice` -> is unique (property)
59. A Dropdown attribute -> takes (property)
60. Validation -> reports (yes)
61. The plan -> reports (yes)
62. Translate -> imperative
63. Validate, Register, [Create...] -> imperatives
64. To map ... see -> imperative

Rewrites after the walk: 3 (9, 48, 53).

1. "Registering a sync configuration loads no schema." -> "Registration loads no schema."
2. "The optional `diffsync_flags` list under `configuration` changes what a plan contains." -> "Add the optional `diffsync_flags` list under `configuration` to change what a plan contains."
3. "The destination schema decides two rules" -> "Two rules come from the destination schema".

## Verb walk (non-technical verbs and expressions)

1. "maps" -> product term (mapping)
2. "start a new file" -> literal
3. "reaches" (an address the container can reach) -> network sense, literal
4. "replace" (environment variables do not replace the url) -> literal
5. "holds" (a key holds) -> container sense; 6 uses; kept, product docs use it
6. "removes the creates" -> literal (leaves them out of the plan)
7. "leaves them out" -> product term ("left out")
8. "break" (a rule) -> figurative; replaced: "does not follow"
9. "filter one of them" -> product term
10. "build a unique name" -> literal
11. "decides"/"comes from" -> see rewrite 3
12. "registers without an error" -> literal

Replaced: 1 (8). Applied in the file.
