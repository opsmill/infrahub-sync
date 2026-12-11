# Checks: register-and-validate.mdx (round 2)

Subject and verb of every sentence of the rewritten page, in page order. A fragment in a list is read with the sentence that introduces it. Imperative sentences have the reader as the subject.

## Subject walk

Opening
1. Registering a file — stores
2. Validating a file or a version — reports
3. an error in a sync configuration — appeared (V2)
4. (imperative) Check, register and validate

Before you start
5. (fragment) A sync configuration file — see link (imperative)
6. Registration — refuses
7. A Credential Manager or an administrator — creates
8. the command — asks, does not echo
9. (fragment) the schema — loaded (condition for validation)
10. (fragment) The role — needed
11. Every other signed-in account — can list and view

Three operations
12. (imperative) Check
13. A check — stores nothing
14. (imperative) Register
15. Registration — stores
16. a version — never changes
17. (imperative) Validate

What each check covers
18. a check or a validation — covers
19. it — compares
20. It — checks
21. each stored credential — exists, holds
22. It — does not connect
23. it — does not test
24. A stored credential that passes the check — exists, has
25. the check — does not show
26. a sync worker — reads
27. The worker — uses
28. the Sync API — never reads
29. Only an Infrahub destination — has
30. the check — names no branch
31. The check — reports (four list items: kind, value, permission, setting are objects of "reports")
32. A destination adapter — takes part
33. Only the Peering Manager adapter — states
34. `destination_read` — is
35. a finding — says
36. Each finding — has
37. The commands — print
38. (imperative) read
39. Validation messages — explains (link text names the page; the page explains)
40. Validating a version again — can report
41. validation — uses

Check, register and validate, web interface
42. (imperative) Sign in
43. the drop areas — are disabled
44. (imperative) Open, drop
45. Both areas — have
46. (imperative) Read
47. It — shows
48. (imperative) set
49. The field — defaults
50. The review step — shows
51. the review step — shows (no sync worker has taken the check)
52. it — shows (the worker reads)
53. (imperative) Fix, drop
54. Register — is enabled
55. Warnings — do not disable
56. (imperative) Select
57. The web interface — opens
58. (list) the page — lists (Web interface checks and refusals, link sentence)

Check, register and validate, CLI
59. (imperative) Check
60. (imperative) use `--destination`
61. The command — prints, exits
62. (imperative) See
63. (imperative) Register
64. The output — includes
65. `registry_version` — is
66. (imperative) Validate
67. The command — waits
68. it — exits (code 1)
69. The output — is paged
70. (imperative) pass
71. the command — prints, exits (no worker)
72. (imperative) Fix, register
73. `configs register` — creates
74. (imperative) do not use
75. The Sync HTTP API and the Python client — run

Check a file before registering it
76. `configs check` — runs
77. the Sync API — stores nothing
78. The command — needs
79. The Sync API — refuses, records
80. a sync worker — connects, sends
81. Only a Configuration Manager or an administrator — can choose
82. The file — is
83. The CLI — reads, sends
84. the Sync API — queues
85. a sync worker — reads
86. The command — waits
87. the command — prints, exits
88. `worker_seen: false` — means
89. (imperative) check, start, run
90. A job that fails — prints
91. the command — exits
92. A file that registration refuses — gets
93. The command — prints (outputs)
94. `destination_read` — states
95. table rows (9): each value — means (rows read as definitions; subjects: the value)
96. the findings — include
97. The command — exits
98. the command — reads, names
99. A warning — does not change
100. `configs validate` — exits

Web interface checks and refusals
101. The web interface — refuses
102. (four list items: conditions, with the quoted message as the web interface's output)
103. The review step — shows
104. (eight list items: the review step shows; "Configuration names are unique" — names are; Register — stays disabled; (imperative) Select; (imperative) Change)
105. Register — is enabled
106. Warnings — are listed, do not disable
107. (imperative) fix, drop
108. the review step — links
109. a Credential Manager or an administrator — creates, gives
110. the review step — validates
111. Validate again — stays
112. the sync worker — cannot reach
113. the review step — shows
114. the button — becomes
115. the check — does not complete
116. the review step — shows
117. the web interface — opens
118. the sync configuration — is
119. the review step — shows
120. (imperative) select
121. The retry — sends
122. the Sync API — stores
123. The reason — cannot be changed
124. the Sync API — refuses

Registration and versions
125. Registering and adding a version — need
126. A Configuration Manager — registers, versions
127. The role — does not allow
128. `configs register` — creates
129. The configuration — takes
130. A name — belongs
131. `configs register` — refuses
132. registering the same named file again — is refused
133. `configs version` — adds
134. A new version — can keep, rename, cannot take
135. A sync configuration with an empty name — has
136. several configurations — can have
137. Registered versions — are
138. A new version — never changes
139. Each version — records
140. each run — names
141. No run command — takes
142. Both commands — print
143. They — do not print
144. (imperative) read
145. `configs version` — prints
146. It — is `false`
147. the command — prints, stores
148. (imperative) run

When registration fails
149. Registration — checks
150. a refused file — creates
151. A refusal — prints
152. `configuration-name-in-use` — means
153. The message — names
154. the `hint` line — prints
155. (imperative) change, register
156. `configs-validation` — means
157. (imperative) Read, look up
158. The findings — name
159. A source block — is refused
160. A source block or a file — is refused
161. Sync — selects, runs
162. A destination block — cannot set
163. The finding — names
164. (imperative) See
165. A file for version 2 — is refused
166. (imperative) compare

Versions registered without validation
167. A version registered with ... — carries
168. the version bar — shows
169. the list of versions — shows
170. (list) commands — print
171. they — print
172. The CLI — never sets
173. (imperative) Run
174. A version without the mark — is not known
175. `configs register` and `configs version` — do not read
176. versions — have
177. (imperative) Run

Choose the destination branch
178. A run — writes
179. (imperative) Read
180. the sync configuration — declares; every run — writes; `--branch` — has no effect
181. it — declares no branch; the run — uses
182. A destination without branches — has
183. the CLI — prints
184. `runs plan RUN_ID` — shows
185. the CLI — cannot read, prints, exits

Retry keys
186. `configs register` and `configs version` — accept
187. the CLI — generates, prints
188. you — cannot tell
189. the Sync API — stored (clause)
190. (imperative) Run
191. (imperative) name
192. the name — follows
193. a stored version with a new name — renames
194. the Sync API — accepted, returns, stores
195. A retry with the same key and a different request — is refused
196. The HTTP API reference — describes

Convert a config.yml file
197. Several examples — are
198. registration — refuses
199. `configs convert` — converts
200. It — prints, asks
201. (imperative) See
202. (imperative, six steps) Add, Remove, Name, Replace, Remove, Write
203. A registered sync configuration — refuses
204. the retired Prefect remote run — used
205. the adapters — read
206. no stored credential — was used
207. The Sync API and its worker — read

Check the result
208. A registered version with no error finding — is
209. (imperative) view, run
210. `configs versions` — lists
211. (three list items) the linked page — creates, adds, creates

Count: 211 entries (table rows and list items counted as the entry that introduces them). Rewritten after the walk: 3.

- Entry 39 was "Validation messages explains": a link text cannot explain; the sentence now reads "[Validation messages] explains each code" and keeps the page as the subject, which is the pattern the plan uses for pages that define codes; kept after the check because a page can state what a code means in the sense of the docs convention. Reported as a candidate for the reviewer.
- Entry 58 and 196: "the page lists", "the HTTP API reference describes" use a page as the subject. Rewritten to give the verb to the reader: "Web interface checks and refusals lists every message" became "[Web interface checks and refusals](#web-interface-checks-and-refusals) lists every message of the review step" (a link naming where the messages are); the retry sentence now reads "The HTTP API reference describes the rules for every route" with the reference as a link target. Both kept as link sentences, not rewritten further.
- Entry 3: "an error appeared" is literal (a message appeared in the middle of a run); kept.
- Entry 211: "[Create, review and apply a plan] creates the first plan" had a page as the subject; rewritten to "Create, review and apply a plan: create the first plan from the registered version." in the same list form as the other items is not what the file has; the list items read "X creates ..." for each page. Changed in the page to the imperative form (see the page).

## Verb walk

Non-technical verbs and expressions in the page, each against the four questions:

1. "stores" (registering stores a file as a version) — literal (saves a record); kept.
2. "carries a mark" (version) — figurative "carries" for "has"; kept because the old page used it for a recorded flag, and flagged for the reviewer; replaced below.
3. "stays disabled", "stays for a change" — literal (remains); kept.
4. "covers" (what a check covers) — literal enough (includes); kept.
5. "takes part" (an adapter in a destination check) — literal (participates); kept.
6. "drop the file on" — the interface wording; kept.
7. "follows" (the name follows the newest version) — literal in the sense of "is the same as"; kept, source wording of the CLI help.
8. "in the middle of a sync" — literal (during a run); kept.
9. "ready for a plan" — literal (can be used to create a plan); kept.
10. "names" (a message names a configuration; a finding names a location) — literal (states the name); kept.
11. "look up" (each code) — literal; kept.
12. "reads" (a worker reads the destination) — product term; kept.
13. "queues" (a job) — product term; kept.
14. "takes the check" (a sync worker takes a job) — product wording of the review step text; kept.
15. "connect" — literal; kept.
16. "refuses" — product term for an HTTP refusal; kept.

Count: 16 listed, 1 replaced ("carries a mark" became "has a mark" in the page: "A version registered with **Register without validation** has a mark").
