# Checks: the Infrahub adapter page

Page: `docs/docs/integrations/infrahub.mdx`. Method: every prose sentence of the rewritten page (code blocks, tables and MDX
comments removed, then split on sentence ends) was listed with its grammatical subject and verb, and each subject was tested
against its verb (rule `01-principles/checking-prose.md`). Tables were checked separately below.

## Subject walk: 139 sentences

Numbering is from the draft before the fixes. "OK" means the subject can perform the verb, or the sentence is a definition or a
property. Sentences marked FIXED were rewritten; the new wording is given.

1. adapter / connects: OK
2. it (adapter) / writes; plan / lists; it / reads: OK
3. you (imperative) / read, write, choose, decide, find: OK
4. adapter / can be: OK (definition)
5. registration / refuses: OK (product behavior)
6. adapter / reads; validation / can report: OK
7. it (adapter) / writes: OK
8. destination / is: OK
9. adapter / reads, writes: OK
10. sync configuration / syncs: OK (property of the file's direction)
11. adapter / is part of; you / install: OK
12. release / runs: FIXED. A release does not run a sync. Now "A sync uses the adapter included in the installed Infrahub Sync release".
13. Sync API / refuses: OK
14. adapter / uses: OK
15. sync / needs: OK
16. adapter / needs: OK
17. destination block / names, holds: OK (property of the file)
18. worker / gets, reads: OK
19. you / see: OK
20. you / create, give: OK
21. Infrahub Sync / records: OK
22. administrator / becomes: FIXED. Now "Infrahub Sync records the administrator as the source of every value".
23. syncs / write; Infrahub / cannot tell apart: OK
24. destination block / is from: OK
25. source block / has: OK
26. worker / connects: OK
27. you / edit, register, create: OK
28. validation / refuses; credential / supplies: OK
29. it (validation) / refuses: OK
30. settings / are described: OK (passive; the page section describes them)
31. `branch` / takes precedence: OK (property of a setting)
32. option / applies; `main` / applies: OK
33. variable / does not change: OK
34. branch / must exist: OK
35. plan / reads: OK
36. adapter / reads, requests: OK
37. larger page / needs, makes: FIXED. Now "With a larger page, a read sends fewer requests and each response is larger."
38. more pages / add: FIXED. Now "Reading more pages at the same time adds load".
39. you / set: OK
40. setting / takes precedence: OK
41. page size / is; adapter / reads: OK
42. `parallel_read_kinds` / listed: OK (property of the setting)
43. read / is; list / has no effect: OK
44. sync configuration / registers, runs: FIXED. A file does not register itself. Now "You can still register and sync a sync configuration that sets it".
45. it / is accepted: OK (passive; validation accepts)
46. request / times out: OK
47. variable / does not change: OK
48. `verify_ssl: false` / turns off: OK (setting property)
49. you / see: OK
50. url and token / are: OK
51. variables / do not replace: OK
52. Infrahub / records: OK
53. settings / decide: FIXED. Settings cannot decide. Now "You set what a sync records with the `source`, `owner` and `protect` settings".
54. import account / is: OK (definition)
55. Infrahub Sync / reads: OK
56. import account / is recorded: OK (passive; Infrahub Sync records)
57. plan / records: OK
58. apply / refuses; message / names: OK
59. apply / refuses: OK
60. nothing / is written; you / create: OK
61. `source` and `owner` / name: OK (setting property)
62. kind / is: OK
63. registration / refuses: OK
64. Infrahub Sync / looks up: OK
65. plan / stops, names: OK
66. apply / makes the check: OK
67. there / is: OK
68. renaming or deleting / affects: FIXED. Now "These four kinds are branch-agnostic in Infrahub. When you rename or delete the node on any branch, the change applies on every branch, and after a deletion the next plan or apply of each sync that names the node stops."
69. V2 file / named: OK (property of the file)
70. page "Move from V2 to V3" / converts: FIXED. A page does not convert. Now "When you convert a V2 file as Move from V2 to V3 describes, that name becomes …".
71. there / is: OK
72. you / name: OK
73. owner / is set: OK (passive; the sync sets it)
74. update / does not change: OK
75. `runs plan` / shows: OK
76. running / does not change: OK
77. `protect` / is: OK
78. sync / marks: OK
79. sync / sends; value / stays: OK
80. earlier releases / protected: FIXED. A release does not act. Now "Syncs run with earlier releases protected every value they wrote."
81. flag / changes; what / is described: OK
82. values / keep: OK (property)
83. sync / writes; it / records: OK
84. edge / is: OK
85. `runs plan --detail` / shows: OK
86. you / use, find: OK
87. Infrahub / records: OK
88. field / shows: FIXED. A field does not show anything. Now "the plan shows `not recorded` for every field".
89. field / shows: FIXED. Now "For a field with no record in Infrahub, the plan shows `not recorded`."
90. line / shows: OK
91. plan / displays: OK
92. it (plan) / does not stop: OK
93. you / give: OK
94. object permissions / use: OK (Infrahub's own wording for a permission's decision value)
95. account / needs: OK
96. peer / needs: FIXED. The account needs the permission, not the peer. Now "the account needs `view` on … because the peer kind `DcimGenericDevice` is a generic."
97. account / needs; apply / does not delete: OK
98. Infrahub / refuses; run / reports: OK (was "names"; changed to "reports", the word the CLI uses)
99. scheduled sync / needs: OK
100. section "Branch review" / lists: FIXED. Now "they are listed under Branch review".
101. adapter / writes: OK
102. it / deletes; plan / lists; apply / skips: OK
103. node / needs: OK (property)
104. you / list, map: OK
105. key / cannot contain: OK
106. plan / checks, refuses: FIXED to "Infrahub Sync checks … and refuses", because the check runs before the plan reads data.
107. section / has: OK (link text, property)
108. name / is: OK
109. values / come from; example / uses: OK
110. `reference` / names: OK (key property)
111. rules / are: OK
112. sync / deletes: OK
113. plan / reads: OK
114. Infrahub Sync / does not load: OK
115. you / load, see: OK
116. you / check: OK
117. command / shows: OK
118. administrator / replaces: OK
119. you / check: OK
120. worker / does not read: OK
121. validation and plan / report: OK
122. you / check, load: OK
123. commands / print; `runs results` / shows: OK
124. you / add: OK
125. Infrahub / refuses; plan / continues, shows: OK
126. plan / stops: OK
127. you / create, correct, register: OK
128. message / names; token / changed: OK
129. you / create: OK
130. plan / records, was saved; you / create: OK
131. error / names: OK
132. you / see: OK
133. you / check: OK
134. Infrahub Sync / writes; `order` list / sets: OK
135. peer / stops: FIXED. A peer does not stop a plan. Now "When a peer cannot be identified, the plan stops."
136. you / list, create: OK
137. you / trust: OK
138. you / use: OK
139. (sentence 70 continued, split by the extraction script; counted with 70)

Result: 139 sentences listed; 16 rewritten where the subject could not perform the verb or a better subject existed.

## Table cells

- Settings table, column "What it sets": each cell names what the setting sets; "Deprecated, has no effect" is a property. OK.
- Permissions table, column "Needed for": noun phrases. OK.

## Verb walk: 41 non-technical verbs and expressions

Each was tested against the four questions in `01-principles/voice-and-tone.md` (metaphor carrying meaning; literal misreading;
a more direct product term; natural after the fix).

| Verb or expression | Sentence | Verdict |
| --- | --- | --- |
| connects | 1, 26 | Literal. Kept. |
| writes / reads | 2, 9, 35 | Literal. Kept. |
| lists | 2, 102 | Literal. Kept. |
| refuses | 5, 13, 28 | Product's own word. Kept. |
| holds | 17 | Literal (the file contains). Kept. |
| gets | 18 | Literal. Kept. |
| records | 21, 52 | Product's own word. Kept. |
| becomes (the source) | 22 | Hid the actor. Replaced with "records". |
| tell apart | 23 | Literal. Kept. |
| has the same shape | 25 | Plain. Kept. |
| takes precedence | 31, 40 | Standard technical phrase. Kept. |
| applies | 32, 68 | Literal. Kept. |
| add load | 38 | Literal. Kept. |
| times out | 46 | Technical term. Kept. |
| turns off | 48 | Literal. Kept. |
| decide | 53 | Settings cannot decide. Replaced with "You set". |
| answers for (the data) | 53, 72 | Idiom for "responsible for". Replaced with "is responsible for" (twice). |
| looks up | 64 | Technical term. Kept. |
| stops | 65, 126 | Literal. Kept. |
| no fallback | 67 | Technical term. Kept. |
| tied to a branch | 68 | Figurative. Replaced with Infrahub's term "branch-agnostic". |
| affects | 68 | Vague. Replaced with what happens: "the change applies on every branch … stops". |
| converts | 70 | Wrong actor. Rewritten. |
| marks | 78 | Literal (sets a flag). Kept. |
| stays protected | 79 | Literal. Kept. |
| keep (their owner) | 82 | Literal. Kept. |
| allocates | 84 | Infrahub resource-pool term. Kept. |
| spot | 86 | Informal. Replaced with "find". |
| displays | 91 | Literal. Kept. |
| names (the permission) | 98 | Changed to "reports". |
| upsert | 101 | Technical term. Kept. |
| skips | 102 | Literal. Kept. |
| find it by | 103 | Literal. Kept. |
| come from | 109 | Literal. Kept. |
| print | 123 | Literal. Kept. |
| continues | 125 | Literal. Kept. |
| trust (a certificate authority) | 137 | TLS term. Kept. |
| is part of | 11 | Literal. Kept. |
| supplies | 28 | Literal. Kept. |
| sends | 37, 79 | Literal. Kept. |
| is responsible for | 53, 72 | Literal. Kept. |

Result: 41 listed; 8 replaced.

## Absence questions

- Does the page name the situation that makes it relevant? Yes: the second paragraph lists the four moments a reader opens it
  (reasoned; outline fact 1.3, marked for confirmation in the outline).
- Does every `##` opener say what the section is for? Checked each: Direction, Requirements, The stored credential, Example sync
  configuration, Settings (table first; acceptable for reference), Where each value came from, Permissions, What the adapter
  writes, Example mapping, Limits, Troubleshooting.
- Can the reader decide something after reading? Which account and token to create, whether to set an owner and protection, which
  permissions to grant, and what each refusal means.

## Revision round (2026-12-10)

Changed or new prose, subject and verb listed. The second paragraph now reads "To write to Infrahub, name this adapter in the
destination block… The sections below cover…"; the absence question above still holds (it names the topics a reader comes for).

Subject walk, 9 sentences:

1. "To write to Infrahub, name this adapter in the destination block…": reader (imperative) / name. Acts.
2. "The sections below cover the Infrahub account and token…": sections / cover. A section cannot act; kept as a pointer that names three topics. It replaces "Read this page when…".
3. "A sync uses the adapter included in the installed Infrahub Sync release.": sync / uses. Acts.
4. "A sync configuration that sets it to a list of kinds named in `schema_mapping` still registers and syncs…": sync configuration / registers, syncs. Property; kept.
5. "Registration refuses it with `invalid-parallel-read-kinds` when…": registration / refuses. Product behavior; kept.
6. "The values that an earlier release wrote keep their owner and protection flag.": values / keep. A value holds a flag; kept.
7. "The next time a sync writes such a value, it records the current source.": sync / records. Acts.
8. "[The destination key] has the rules…": linked page / has. Pointer; kept.
9. "[Map fields…] describes the rules… and the [reference] lists every key.": pages / describe, list. Pointers; kept.

Verb walk, 12 verbs: name, cover, uses, included, registers, syncs, refuses, keep, records, has, describes, lists. All literal; none
replaced. Removed in this round: the resource-pool sentence (`clear_lineage_on_pool_edges` docstring in `infrahub.py` says no V3
write path allocates from a pool) and the `adapters list` clause (no source).
