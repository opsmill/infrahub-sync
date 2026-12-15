# Checks: Troubleshoot a deployment

Page: `docs/docs/deploy/troubleshoot.mdx`. Old length 73 lines, new length 149 lines (a table row is one line). TODO count: 2 before and 2 after. The Kubernetes TODO is narrowed (the start check is now written from the code and `install/overview.mdx`); the TODO for the worker on another container network stays.
The walks below were run on the final text, after the first draft was rewritten. Every sentence and every table cell with a verb is listed; a symptom cell that only quotes a label, a message or a command is listed as "quoted" with no verb. The items are numbered in page order.

## Subject walk (subject -> verb; verdict)

Opening
1. an installation -> does not start; a service -> stops; the CLI -> cannot connect (reader's symptom); you -> find, apply (reader)
2. The tables -> describe (literal)
3. you -> follow (reader)

Check the state first
4. you -> check, run, read
5. you -> read
6. `/api/health` -> does not answer; `docker compose ps` -> shows; `sync-api` -> is stopped (state)
7. you -> read
8. Infrahub Sync -> removes
9. you -> share, read
10. the validation -> reports; you -> look up
11. the message -> can change; the code -> does not change (property)

Failures before the start
12. Docker Compose -> reports; you -> run
13. Compose -> fails to parse
14. the Compose file -> holds; Compose -> supports
15. your Compose -> is older (state)
16. you -> upgrade
17. you -> check
18. quoted message
19. a required value -> is missing or empty (state)
20. Compose -> prints; a container -> starts
21. you -> set
22. the command `docker compose config --quiet` -> prints, names
23. a pull error -> names (an error message names the image)
24. Compose -> cannot pull
25. you -> check; the host -> reaches
26. your mirror -> requires; you -> run
27. you -> read
28. the command `up` -> fails
29. another process -> uses; Compose -> publishes
30. Compose -> publishes
31. you -> set, run
32. you -> applied; the override -> turns on; the port -> is (state)
33. you -> read
34. the services -> run
35. a variable -> overrides (precedence)
36. you -> unset, run
37. a service -> fails; you -> set
38. the `docker-compose.yml` -> can use; an older image -> does not have
39. you -> fetch, run

Failures of the start-up job
40. `sync-bootstrap` -> runs; `sync-api`, `sync-worker` -> start; it -> completes
41. the job -> fails; neither -> starts
42. you -> read
43. the job -> reports, logs; the detail -> can hold
44. you -> run, remove; the job -> is safe to repeat (state)
45. quoted name
46. the job -> cannot reach; the store -> answered
47. you -> run, read
48. you -> check; the host -> reaches
49. the job -> refuses; the store -> refuses
50. you -> read
51. the job -> could not read, could not create
52. you -> run, read, run
53. a work pool -> exists; a setting -> names
54. you -> set, run
55. the job -> could not apply; a deployment -> runs syncs
56. you -> read, run
57. the job -> could not open, set up, write
58. you -> read, check
59. the database -> was created, holds
60. the lines -> name
61. Infrahub Sync -> does not upgrade
62. you -> replace; replacing the installation -> deletes (an action of the reader)
63. you -> can register
64. the job -> could not create
65. the line -> names
66. you -> read, run

Failures after the start
67. failures -> appear; a container -> is not running; a service -> exited; the report -> names; a component -> is down
68. a container -> is running (state)
69. the installation -> is stopped (state)
70. you -> run
71. a service -> exits; its log -> reads
72. the start check -> found; the record -> is missing, names
73. the refusal -> occurs; a service -> starts; the job -> writes; you -> changed
74. a line -> names, means; the process -> cannot reach
75. you -> run
76. Compose -> runs; its image -> changed; the job -> writes
77. you -> follow; a database -> cannot be reached (state)
78. `/api/health` -> shows; the worker -> is unhealthy (state)
79. the worker -> stopped sending
80. Docker -> lists; the health check -> fails; Docker -> marks
81. Docker -> runs; a container -> shows as paused
82. `/api/health` -> lists; a heartbeat -> is older (state)
83. you -> read, run
84. the stored records -> stay
85. a sync -> was writing, ends; the worker -> stopped; you -> read
86. `/api/health` -> shows
87. one PostgreSQL service -> holds; both components -> are down (state); `postgres` -> is stopped (state)
88. you -> read, run
89. `postgres` -> runs; you -> read, check
90. a password -> does not change; `db-bootstrap` -> creates; a role -> does not exist
91. this release -> has (possession); you -> read
92. `/api/health` -> shows
93. the object store, the Prefect server -> cannot be reached, cannot serve
94. the `error` field -> names
95. you -> read, run
96. you -> check
97. a value -> has no effect
98. a container -> reads; Compose -> creates
99. a restarted container -> keeps
100. you -> run
101. you -> follow
102. the command -> cannot be undone (effect of the command)
103. you -> read

A `sync-api` that stops because a setting is not valid
104. `sync-api` -> checks
105. a setting -> is not valid; `sync-api` -> exits; its log -> names
106. you -> correct, run
107. the log -> reads
108. the address -> is not valid (state)
109. you -> set, leave
110. you -> read
111. the log -> names
112. the password -> has, is
113. you -> set
114. the log -> names
115. the token -> has, holds, starts, is
116. you -> set; a token -> meets; `admin` -> has
117. the log -> names
118. the key -> is not, does not decode
119. you -> set
120. Infrahub Sync -> does not support
121. you -> read
122. the log -> names
123. the token -> does not meet, equals, is
124. a message -> means; an account -> exists; the installation -> does not manage
125. you -> set; a token -> meets, differs
126. you -> delete
127. the log -> names
128. the value -> is not (state)
129. you -> set, leave
130. the log -> names
131. two variables -> are not (state)
132. you -> set

Failures of `infrahub-sync` commands
133. the CLI -> sends
134. the CLI -> sends; `login` -> saved
135. the CLI -> reads
136. the `cli` service -> reads; you -> run; your shell -> exports
137. Compose -> uses
138. the `cli` service -> keeps
139. a command -> fails, prints
140. you -> find; a column -> matches
141. quoted label
142. the CLI -> has no token; a variable -> is empty; a session -> exists
143. you -> run, set
144. you -> set
145. quoted label
146. a variable -> is not; a session -> ended
147. the CLI -> sent, removes, prints
148. you -> set
149. a variable -> is empty; `admin` -> has; you -> set, run; `sync-api` -> applies
150. you -> create
151. a value -> overrides; your shell -> exports; you -> change, unset, open
152. quoted label
153. the token -> has expired
154. you -> create, delete
155. quoted label
156. the account -> lacks; the command -> needs
157. a variable -> holds; Infrahub Sync -> accepts
158. you -> send; an account -> holds; the command -> needs
159. a refusal -> names; roles -> allow
160. you -> read
161. quoted label
162. a variable -> is empty, is not, holds
163. you -> set, pass
164. the CLI -> adds
165. quoted label
166. the CLI -> cannot reach; the request -> timed out
167. you -> run; `sync-api` -> runs
168. you -> check
169. Compose -> publishes; a variable -> names
170. quoted label
171. something -> answered
172. you -> check
173. a variable -> holds
174. quoted label
175. a version -> is; the CLI -> cannot use
176. the lines -> show
177. you -> use
178. the `cli` service -> runs
179. a sign-in -> is refused; the password -> is right (state)
180. Infrahub Sync -> refuses
181. an administrator -> runs
182. an administrator -> can unlock
183. restarting `sync-api` -> ends (an action of the reader)
184. you -> read
185. the `cli` service -> cannot read
186. the container -> runs; users -> must be able to read
187. you -> run, mount
188. you -> read

Kubernetes
189. a pod -> logs, exits; the start check -> refuses
190. Kubernetes -> restarts; the Job -> has written
191. you -> read; a pod -> stopped
192. you -> read; services -> start

Problems when you register or run a sync
193. the installation -> causes
194. `plan`, `apply`, `sync` -> print
195. you -> read; data -> causes
196. registration -> is refused (passive; the refusing actor, Infrahub Sync, is named in the row below it)
197. the sync configuration -> names; the credential -> does not exist
198. Infrahub Sync -> refuses; a version -> names
199. an administrator -> creates; the command -> asks, does not show
200. you -> read
201. you -> read
202. registration -> is refused
203. an adapter -> is installed; the sync configuration -> declares; a name -> is misspelled
204. you -> check
205. a manager -> installs
206. you -> read
207. a run -> fails
208. the worker -> cannot load; the source -> names
209. the command -> prints
210. you -> read
211. commands -> fail; the log -> says; a name -> is not known
212. the worker -> is not connected; a network -> holds; the configuration -> names
213. `localhost` -> is
214. you -> give, register, plan; the worker -> reaches

When a write may have reached the destination
215. a sync -> stopped, wrote, may have changed; a worker -> stopped
216. you -> apply (negated)
217. the command -> prints
218. you -> read; something -> reached
219. you -> resume, create

Count: 219 items listed. Rewritten after the walk: 27 (the cases where a page, a command, a restart, a release, an address or the earlier build was the subject: `[Recover a failed sync]` covers; `[Check health]`, `[Read logs]`, `[Set the three required values]`, `[Choose an image on Docker Compose]`, `[Use your own S3-compatible store with Compose]`, `[Start order and the bootstrap record]`, `[When a run cannot load its adapter]`, `[When a run cannot get its values]`, `[Find why the sync failed]`, `[Check the changes with an unknown result]`, `[Create API tokens]` and `[Stop, restart, and reset]` describe, list or show; `[Replace the installation with a fresh one]` deletes; "the Sync API publishes" became "Compose publishes"; "This happens" became "The refusal occurs"; "A restart keeps the stored records" became "The stored records stay"; "`restart` keeps the old environment" became "A restarted container keeps"; "its health check turns `unhealthy`" became "Docker marks it `unhealthy`"; "A paused container runs no health check" became "Docker runs no health check"; "The image runs as user ID 10001" became "The container runs"; "An address with `localhost` reaches the worker" became "`localhost` is the worker container"; "A Compose file ... can expect" became "can use"; "The Sync API listens on 127.0.0.1" became "Compose publishes"; "the earlier build also allows another remedy" became "you can also register"; "Changing the key ... is not supported" became "Infrahub Sync does not support changing"; "the data of a source produces" became "causes").

## Verb walk (non-technical verbs and expressions; verdict)

1. reports (Compose reports failures): literal (prints). Kept.
2. holds (file holds a script; PostgreSQL service holds a database; a variable holds an address): first meaning, contains. Kept.
3. holds (a process holds a port): replaced by "already uses".
4. overrides (a shell variable over `.env`): literal precedence. Kept.
5. names (a log, a line or a field names a variable): gives the name of. Kept.
6. applies (`sync-api` applies a token): term used by the sources (`apply_admin_account`). Kept.
7. stay (records stay after a restart): literal. Kept.
8. ends (a refusal, a session, a sync): literal. Kept.
9. hung (a hung worker): standard term for a process that does not respond. Kept.
10. marks (Docker marks a container unhealthy): literal. Kept.
11. lists (Docker lists; `/api/health` lists): literal. Kept.
12. takes both down: replaced by "both components are `down`".
13. breaks a rule: replaced by "does not meet a rule".
14. follows (a token follows rules), two places: replaced by "meets".
15. produces (data produces errors): replaced by "causes".
16. reaches (a host reaches a registry or an endpoint; a worker reaches an address): network term. Kept.
17. leave the variable empty (two places) and "leave it empty": means "set no value"; the logs page uses the same phrase. Kept.
18. causes (the installation causes problems): literal. Kept.
19. lacks (an account lacks a permission): literal. Kept.
20. begin again: replaced by "start again".
21. occurs (a refusal occurs): literal. Kept.
22. appear (failures appear after the job completed): literal. Kept.
23. fails (a command, a run, a service): technical. Kept.
24. answered (a store, something answered): technical. Kept.
25. refuses (Infrahub Sync refuses a name): technical, used by the sources. Kept.
26. exits (a process exits): technical. Kept.
27. sends (the CLI sends a token): technical. Kept.
28. matches (a column matches a label): literal. Kept.
29. restarts (Kubernetes restarts a pod): technical. Kept.
30. keeps (a container keeps its environment; the `cli` service keeps no session): literal (retains). Kept.
31. mount (a file): technical. Kept.
32. pass (`--api-url`): technical. Kept.
33. check, run, read, set, fetch, unset, create, delete, replace, correct: literal.
34. See (a pointer to a page), eight places: replaced by "Read".
35. reads from release 2.24: replaced by "supports from release 2.24".
36. "means" (a line or a message means that ...): a log line means; literal enough. Kept.

Count: 36 verbs and expressions listed; 8 of them replaced (items 3, 12, 13, 14, 15, 20, 34 and 35), in 16 places: "holds" a port, "takes both down", "breaks", "follows" twice, "produces", "begin", "See" eight times, and "reads from release".

## Naturalness read

Read once, top to bottom, after the last edit. The tables repeat "Read the log of X, then run `docker compose up -d --wait`" because the actions are the same; no finding. The Cause column of two rows holds three or four sentences (worker, `postgres`): kept, because each sentence is a separate cause or a separate consequence a reader looks for. The opening names the three situations and the way to find the row; no sentence says only that a section exists.

## Mechanical checks

- `uv run rumdl check docs/docs/deploy/troubleshoot.mdx`: no issues.
- `vale docs/docs/deploy/troubleshoot.mdx`: 0 errors, 0 warnings, 0 suggestions (the heading "CLI failures" warned on sentence case and was renamed).
- Word check (`simple`, `simply`, `easy`, `easily`, `just`): no match.
- Docs build (`pnpm run build`): SUCCESS, no broken links. All 31 internal links resolve to an existing file and heading (script over the page).
- Test `tests/compose/test_documentation.py` 536-545 needs `INFRAHUB_SYNC_API_TOKEN` and `INFRAHUB_SYNC_ADMIN_ACCOUNT_TOKEN` on the page: both present.
