# Checks: Prometheus adapter page

Page: `docs/docs/integrations/prometheus.mdx`. Walks from `checking-prose.md`, over all prose,
table cells and list items of the rewritten page. Code blocks and MDX comments are not walked.

## Subject walk

Each line: section, subject → verb, verdict. "Rewritten" names the sentence changed during the walk.

1. Opening: the `prometheus` adapter → reads. OK.
2. Opening: a sync → can create and update. OK, a sync is the operation that writes.
3. Opening: you → can build. OK.
4. Modes: the adapter → reads (in one of two modes); you → choose. OK.
5. Modes, scrape: the adapter → reads. Rewritten from "Scrape mode reads".
6. Modes, scrape: every metric → is available; every sample → comes from. OK, property.
7. Modes, API: the adapter → sends. Rewritten from "API mode sends".
8. Modes, API: you → get (data from every target). Rewritten from "It reads every target".
9. Modes, API: each query → must return. OK, PromQL property.
10. Modes: each sync configuration → has. Rewritten from "A sync configuration reads one `url`".
11. Modes: (you) → use, register. OK, imperative.
12. Direction: the declaration → allows. Rewritten from "Version 1.0.1 of the adapter can be".
13. Direction: you → register; the Sync API → refuses. Rewritten from "Registration refuses".
14. Requirements: the Sync image → does not include. OK, property.
15. Requirements: an Adapter Manager or an administrator → installs. OK.
16. Requirements: the Sync API → refuses to register; a run → fails. Rewritten from "registration refuses".
17. Requirements: the first command → records. OK, a command performs its action.
18. Requirements: "Add the OpsMill repository" → records; (you) → give. OK.
19. Requirements: (you) → see. Link sentence. OK.
20. Requirements: the adapter → parses; Infrahub Sync → provides. OK.
21. Requirements: the worker → opens; `url` → must be. OK.
22. Requirements: the worker → runs; `localhost` → is. OK.
23. Requirements: the endpoint → uses; (you) → add. OK.
24. Credential: the stored credential → depends on. Rewritten from "The `auth_method` setting decides".
25. Credential table: the adapter → sends (column header). OK.
26. Credential: a source block → is reported. OK, passive with the code named.
27. Credential: (you) → see. OK.
28. Example: the source block → names. OK, a block names an adapter in this product's terms.
29. Example: each key → is; its value → is. OK, definition.
30. Example: the mapping → refers to. OK.
31. Example: the complete example → is. OK.
32. Example: (you) → load. OK.
33. Example: its `package.yml` → sets, names; (you) → change, register. OK.
34. Settings table cells: definitions with no verb, and "the adapter → checks". OK.
35. Settings: the Sync API → refuses to register. Rewritten from "Registration refuses".
36. Mapping: each sample → becomes. OK, definition.
37. Mapping: `mapping` → names; the entry → maps. Rewritten from "the entry reads".
38. Mapping: `mapping` → takes. Rewritten from "A field reads".
39. Mapping table: definitions; "the source → gives". OK.
40. Mapping: Infrahub Sync → identifies. OK, automatic behavior.
41. Mapping: this entry → maps. Rewritten from "creates one virtual machine node".
42. Mapping: (you) → choose. OK.
43. Mapping: you → map; every plan → records. Rewritten from "An attribute ... is an update".
44. Mapping: a sample → is published; the plan → records; `apply` → does not execute. OK.
45. Mapping: (you) → see. OK.
46. Lookup: (you) → use. Section opener with "Use", allowed below the page opening. OK.
47. Lookup: its arguments → are. OK.
48. Lookup table: the adapter → uses; the value → returned; (you) → pass. OK.
49. Lookup: this entry → sets. Rewritten from "reads".
50. Lookup: an empty `match_path` → returns. OK, the function's argument; reads as `lookup()` behavior.
51. Lookup: the `vm_name` transform → is correct; a scrape-mode sync → reads; `node_uname_info` → has. OK.
52. Lookup: `lookup()` → returns. Rewritten from "an empty `match_path` gives".
53. Lookup: (you) → match, check; the result → has. Rewritten from "an aggregating query drops".
54. Limits: `lookup()` → returns; `or` → does not replace; (you) → pass. OK.
55. Limits: `lookup()` → compares; (you) → write. Rewritten from "A `match_path` ... compares".
56. Limits: `lookup()` → uses; a `device` label → repeats; (you) → join. OK.
57. Limits: `help` and `type` → are; no setting → changes. OK.
58. Limits: `help` → is; `type` → is. OK.
59. Limits: `value` → is. OK.
60. Limits: `url` and `endpoint` → cannot hold; the adapter → sends. Rewritten from "a scrape sends".
61. Limits: a run → fails; a field → maps. Rewritten from "A list attribute ... is refused".
62. Limits: the values → are kept. OK.
63. Troubleshooting, registration items: a setting; (you) → remove, move, give. OK.
64. Troubleshooting: the source block → names. OK.
65. Troubleshooting: the adapter → has. OK.
66. Troubleshooting: a plan → runs; the run → fails. OK.
67. Troubleshooting items: the source block → has; (you) → correct, write. OK.
68. Troubleshooting: the query → failed; (you) → run, check, rewrite. OK.
69. Troubleshooting: the plan → has; (you) → check; the endpoint → publishes. OK.
70. Troubleshooting: a counter sample → is named. OK.
71. Troubleshooting: both metrics → carry. OK.
72. Related pages: link descriptions with imperative or noun phrases. OK.

72 entries, 18 rewritten.

## Verb walk

Non-technical verbs and expressions, with the four questions from `voice-and-tone.md`.

1. "build an inventory" (opening): literal. Keep.
2. "comes from that one target" (modes): literal origin of data. Keep.
3. "is available to the mapping" (modes): literal. Keep.
4. "get data from every target" (modes): literal. Keep.
5. "records the repository" (requirements): product term for storing an adapter source (`managing-adapters.mdx`, "Record an adapter source"). Keep.
6. "under a name of its own" (requirements): literal. Keep.
7. "opens the connection" (requirements): literal network term. Keep.
8. "reaches" (requirements): network term, used by `write-a-configuration.mdx:72`. Keep.
9. "depends on" (credential): literal. Keep.
10. "names" (credential, example): product term for a block that names a credential (`credentials.mdx:135`). Keep.
11. "refers to" (example): literal. Keep.
12. "becomes one record" (mapping): literal conversion. Keep.
13. "takes one of these paths" (mapping): replaced "reads". Keep.
14. "change rarely" (mapping): literal. Keep.
15. "records an update", "records a delete" (mapping): product wording, `schema-mapping.mdx:272`. Keep.
16. "is no longer published" (mapping): literal for an exporter. Keep.
17. "sets each interface's operational status" (lookup): replaced "reads". Keep.
18. "keeps it" (lookup): changed to "the result has only the labels"; "keeps" kept for "check that your query keeps it", which is literal for PromQL label retention. Keep.
19. "replace" (limits, "`or` does not replace it"): literal. Keep.
20. "repeats across targets" (limits): literal. Keep.
21. "kept, not dropped" (limits): wording of `schema-mapping.mdx:97`. Keep.
22. "give `url` with its scheme" (troubleshooting): literal. Keep.
23. "carry the label" (troubleshooting, lookup table): "carry" in its second meaning, "has". Replaced.

Item 23: "carry" fails the first-meaning test from `voice-and-tone.md`. Rewritten to "have" in both
places after this walk.

23 entries, 3 replaced ("reads" twice, "carry").

## Round 3 walks (changed and new prose only)

Subject walk, 35 entries (18 changed sentences and 17 rows of the Troubleshooting table, each with a subject that can perform its verb): administrator/records; Adapter Manager/installs; first command/records; page/computes the name; you/give; Credential Manager/creates; sync-configuration.yml/sets; plan/lists an update; plan/lists a deletion; applying the plan/does not execute; default/is returned; empty match_path/returns; lookup()/treats; label/is not used; Number attribute/accepts and stores; plan/leaves out; field/keeps; adapter/does not drop; and the table rows (cause columns state conditions, symptom columns state what the reader views). Rewritten: 0.

Verb walk, 12 entries: records, computes, returns, treats, accepts, stores, refused, leaves out (Sync vocabulary), keeps, drops, converts, becomes (replaced: "`0` becomes `'0'`" kept, because it states a conversion of type; no figurative use). Replaced: 0.

Naturalness read: the table rows and the limit bullets differ in shape on purpose. Terminology: sync configuration, adapter source, stored credential, Adapter Manager, Credential Manager checked against `dev/guidelines/documentation-vocabulary.md`.
