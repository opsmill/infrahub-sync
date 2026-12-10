# Checks: Create, review and apply a plan (create-review-apply.mdx)

Method: every new or rewritten prose sentence of the 2026-12-10 revision, in page order, subject then verb. Code blocks, commands and the Compose sections that were not rewritten are excluded. Done by reading, not by grep. Sentences carried over unchanged from the earlier draft were read for the same two questions but are not listed.

## Subject walk (64 sentences)

A subject that cannot perform its verb is marked **FIXED**.

1. You -> create, review, verify, apply
2. Nothing -> is written (passive; the apply is named as the only writer in the next sentence)
3. The checksum -> names (identifies a plan; literal)
4. the apply -> writes
5. One person / one account -> can do / can create
6. Infrahub Sync -> has no approval step
7. Every signed-in account -> can create, verify, apply, resume, cancel
8. One account -> can create / another -> can review
9. A refused request -> answers `403` (the status belongs to the response to the request; kept)
10. the message -> names the roles
11. Built-in roles -> describes
12. A team -> finds, shows
13. The apply -> writes
14. the team -> can show
15. the list of changes -> appeared (version 2)
16. (list item) A registered and validated version
17. [Register ...] -> describes both steps
18. [Connect ...] -> describes it
19. The Python client and the HTTP API -> need an API token
20. A version that declares a branch -> writes (metonymy for the sync; kept, same as the earlier draft)
21. the branch of the plan -> is the one you give
22. You -> give the same branch
23. the apply -> refuses a plan
24. you -> type the branch name
25. A destination other than Infrahub -> has no branches
26. The Sync API -> refuses a plan request
27. the web interface -> shows no branch field
28. Start (imperative), choose, enter, select
29. [Use the web interface] -> shows each page
30. `plan` -> asks / waits / prints
31. The worker -> reads, saves
32. It -> writes nothing
33. The CLI -> waits
34. `--wait-timeout` -> changes
35. `plan.checksum` -> is the checksum (definition)
36. [Script syncs ...] -> shows the whole sequence
37. Send (imperative)
38. The Sync API -> answers `202`
39. Read (imperative)
40. [Call the Sync HTTP API] -> has the complete requests
41. `plan --no-wait` -> can return
42. `runs show` -> prints
43. The [CLI reference] -> describes
44. `runs logs` -> prints
45. The lines -> are subject to change
46. The page (web interface) -> shows the checksum
47. It -> lists the records
48. `client.get_plan(run_id)` -> returns
49. `GET /api/runs/RUN_ID/plan` -> returns (a route returns a response; literal in API usage)
50. `runs plan` -> prints
51. A peer -> is printed (passive; the CLI is the implied actor, stated in the previous sentence)
52. `<field> -> no peers` -> means
53. A value in an identity -> is printed
54. On the run, select (imperative)
55. The dialog -> states
56. The Sync API -> checks the account
57. the worker -> does not start the write
58. the stage -> ends `abandoned`
59. The apply -> refuses a plan
60. The failed `destination_binding` check -> names the recorded branch
61. The dialog (withdraw) -> states
62. The run's phase -> becomes `cancelled`
63. A plan -> is withdrawn only while the run is in phase `planned`
64. Cancelling a run -> is refused

No sentence was rewritten after the walk. Sentence 9 and 49 were considered and kept: a request is refused, and a route returns a response, which is how the API reference states both.

## Verb walk (10 non-technical verbs or expressions)

- "names" (a checksum names a plan): means identifies; the CLI help says "binding its reviewed checksum"; kept.
- "withdraw" (a plan): the product's own word (button "Withdraw plan"); kept.
- "stay written": literal, the changes remain recorded in the destination; kept.
- "reach" (changes reach Infrahub): literal, the changes are written; kept.
- "finds problems": literal; kept.
- "shows a change board": literal; kept.
- "picks up" (a worker picks up the write): the earlier draft's word and the code comment's word; the worker starts the stage it was sent. Kept; no clearer term in the code.
- "ends `abandoned`": the recorded terminal state; literal.
- "answers `202`": literal HTTP status.
- "follow" (the stages of a plan): the reader watches `runs show`; literal enough; kept.

## Naturalness read and absence questions

Read continuously. The four interface tabs repeat one pattern (a task statement, then the tab) on purpose: the sections share a shape because the tasks are the same in each interface. The Python and HTTP API tabs are short and link to the pages that carry the full request. Absence questions: the page names the change-process situation (TODO-marked, sourced from the plan entry only); every `##` opener says what the section is for; a reader can decide whether to verify, what to do with left-out records and which branch to give.
