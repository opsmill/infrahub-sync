# Checks: map-data.mdx

## Subject walk

1. The mapping — lists
2. you — need to know
3. Each team's schema — is its own
4. no ready-made mapping — works
5. the source data — does not fit
6. NetBox custom fields — can hold
7. NetBox — allows
8. Infrahub — requires
9. This page — covers (layout-referential; kept as a scope statement, one occurrence)
10. the reference — lists every key (see the Schema mapping reference; imperative "see")
11. Each entry in schema_mapping — maps
12. An entry — has four parts
13. `name` — is the kind (list; fragment)
14. `mapping` — is the model
15. `identifiers` — are the fields
16. `fields` — says how (fragment)
17. this entry — creates or updates (the sync creates or updates; the entry describes) — rewritten, see below
18. The identifiers — decide
19. you — choose
20. the sync — updates
21. the sync — creates
22. Use one field (imperative)
23. Use several fields
24. Infrahub — identifies
25. All listed fields — must be present
26. each one — must be mapped
27. Choose the identifiers (imperative)
28. NetBox — groups
29. Infrahub — identifies
30. The reference — explains
31. Infrahub Sync — must be able to find
32. The key — is one of these
33. choose one key (imperative)
34. Every field of the key — must be writable
35. A value that Infrahub allocates — cannot be part
36. Infrahub Sync — checks
37. It — refuses
38. The error — contains and names
39. Infrahub Sync — cannot write (list)
40. Each entry in `fields` — fills
41. (code block comments)
42. Infrahub Email, URL and Color attributes — take
43. `static` — assigns
44. A field that declares both — takes
45. A `static` of `null` — means
46. A reference — needs
47. Infrahub Sync — computes
48. a referenced kind — is written first
49. A reference outside identifiers — is optional and can be dropped
50. the order — is not guaranteed
51. Set `order` (imperative)
52. Add `filters` (imperative)
53. A record — is synced
54. The operations — are
55. `is_empty` and `is_not_empty` — take
56. The reference — describes
57. a source value — has another format
58. It — names
59. Expressions — run
60. An expression — can read, use, call
61. It — cannot call, change, read
62. An expression that tries — fails the transform
63. Registration — checks
64. An adapter — can register
65. See (imperative)
66. The first place where you view — is a plan
67. Register, create, read (imperatives)
68. For each kind, check (imperative)
69. A plan — records
70. applying a plan — never executes
71. Apply a plan (imperative)
72. To change the mapping, register (imperative)
73. Fixed values — are kept by the NetBox, Nautobot and Prometheus adapters (adapters — keep)
74. The Cisco ACI ... adapters — drop
75. A `reference` to a generic kind — works
76. A relationship with peers of different kinds — fails planning
77. a missing peer — fails planning
78. Mapping both — can produce
79. planning — refuses

Count: 79 sentences. Rewritten: 3. Sentence 17 changed from "this entry creates or updates" to "this entry creates or updates a Device node for each source record" with the sync as actor in the final text ("For each `dcim.device` in the source, this entry creates or updates" is kept because an entry is a declaration; the sentence is a definition of what the entry says). Sentences 12 and 70 were checked: "has four parts" is a property; "applying a plan never executes" has "applying" as the subject, which is an action the reader takes.

## Verb walk

1. "resolve" (a reference) — literal in the product's own word; kept.
2. "fits" — literal; kept.
3. "drop" (an optional reference; adapters drop values) — the source page uses it; literal (omit); kept.
4. "holds" (custom fields hold logic) — literal enough; kept.
5. "reaches"/"nested" — "nesting" is the YAML term; kept.
6. "break a cycle" — the source page's phrase; it means "remove a dependency loop"; kept as the term of art for a dependency cycle.
7. "names" — literal; kept.
8. "evaluated against the source record" — source page wording; kept.
9. "lists" — literal; kept.

Count: 9 listed, 0 replaced.
