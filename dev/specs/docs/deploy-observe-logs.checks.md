# Checks: Read logs

Page: docs/docs/deploy/observe/logs.mdx (Prefect UI section from "Open the Prefect UI" down was kept from the earlier round; its sentences were re-read and checked against code, not rewritten). New or rewritten prose sentences listed below: 88.

## Subject walk (subject -> verb)

1. Infrahub Sync -> has (two kinds of log)
2. The log of a sync -> holds
3. you -> read
4. The logs of the services -> show
5. They -> cover
6. the container platform -> keeps
7. Syncs -> run (on a schedule)
8. you -> read (imperative)
9. a component -> shows `down`
10. OpsMill support -> asks
11. `plan`, `apply` and `sync` -> print
12. The message of the failure -> is in the log (state)
13. you -> find the run ID (imperative)
14. you -> open the sync
15. The Timeline -> lists
16. each step -> has a Log control
17. A step that failed -> opens on its log
18. a step in progress -> adds lines (the web interface does; subject reads as the step; kept, literal UI behavior)
19. you -> switch, enter, select
20. Open in Prefect -> opens the flow run
21. you -> print (CLI)
22. Each line -> holds
23. you -> add `--follow`
24. you -> list events
25. With Docker Compose you -> run
26. The service -> sends the API token
27. A page -> holds 200 lines
28. you -> pass offset
29. The response -> holds only the lines
30. you -> send a GET request (x2)
31. Reading the log -> needs no access (activity as subject; kept)
32. Every account except worker -> can read
33. The log -> can be unavailable (state)
34. Prefect -> deletes
35. the Sync API -> refuses (log-expired)
36. the Sync API -> cannot reach / refuses
37. `runs show` and `runs results` -> keep answering
38. you -> try again
39. you -> open the flow run
40. `runs show` -> prints
41. you -> read the log of a service
42. a component -> shows down
43. a service -> stopped
44. Each service -> writes
45. the container platform -> keeps
46. Infrahub Sync -> has no log forwarding
47. you -> print (Compose)
48. The services -> are
49. `object-store` -> exists
50. The start-up jobs -> have logs
51. A start that Infrahub Sync refuses -> is logged by the service
52. `sync-api` -> logs
53. you -> read (Kubernetes)
54. The Deployments -> are
55. A command on a Deployment -> reads one pod
56. you -> add `--previous`
57. the container -> stopped
58. Infrahub Sync -> prints
59. A line that Prefect handles -> uses the format
60. you -> check the format
61. Infrahub Sync -> replaces
62. A value shorter than six characters -> is not replaced, appears
63. you -> check, share
64. The Sync API -> reads
65. Prefect -> keeps
66. its vacuum service -> deletes
67. The vacuum service -> deletes
68. The Docker Compose file -> sets neither
69. this deployment -> keeps
70. Infrahub Sync -> never deletes
71. you -> set both settings
72. The value -> replaces the default
73. you -> keep and add
74. How long... -> (table cell, noun phrase)
75. The value -> must be
76. you -> add the settings (Compose)
77. The chart -> sets neither
78. Prefect -> keeps
79. The chart -> passes
80. `runs logs` -> fails
81. The record, results, files and events -> stay
82. The Sync API -> records
83. the worker -> records
84. `GET /events` -> orders
85. Containers -> share a clock
86. the Sync API and the workers -> run
87. you -> synchronize
88. a stage result -> can be listed (passive; actor is the endpoint; kept)

Rewritten after the walk: 0 (the passive `a stage result can be listed` kept: the actor is the endpoint named in the previous sentence).

## Verb walk

1. start with the log (not used): removed
2. show / shows (component shows down; Timeline lists; Log control): literal: UI displays
3. keeps (platform keeps logs; Prefect keeps a flow run): literal: retains
4. stay (records stay): literal: remain stored
5. holds (a line holds time, stage...): literal: contains
6. opens on its log: literal UI behavior: the step's log is shown open; kept
7. adds new lines every 2 seconds: literal: new lines are appended
8. handles (a line that Prefect handles): literal: Prefect's logging handler receives it; kept (the word comes from Python logging)
9. replaces ... with ***: literal
10. reads (Sync API reads the log from flow runs): literal
11. sets neither (file sets settings): literal
12. refuses (request): literal: returns an error
13. keep answering: literal
14. reaches / cannot reach: literal: network
15. passes (chart passes variables): literal
16. orders: literal
17. share a clock: literal
18. print (output): literal
19. flow run 'ended': literal

Count: 19 listed, 0 replaced.

## Naturalness read

Read once through. The Kubernetes and Compose sections are close in shape because the platforms differ only in commands; no finding. The tab openers state the interface action.

## Mechanical checks

rumdl: 0 issues (2 MD031 fixed). Vale: 0 errors, 1 warning (sentence case of the existing heading `Open the Prefect UI`, kept because other pages link to its anchor). Word grep for simple, simply, easy, easily, just, e.g., i.e.: 0 matches. Build: SUCCESS.
