# Checks: Plan and apply a sync (overview.mdx)

Uncommitted-style working file, committed here only because the brief asks for it. Method: every prose sentence of the new page, in order, subject then verb; code blocks and commands excluded. Walks done by reading, not by grep.

## Subject walk (33 sentences)

Format: subject -> verb. A subject that cannot perform its verb is marked **FIXED** with the rewrite.

1. Infrahub Sync -> calculates (a plan)
2. The plan -> is calculated / is saved (passive; Infrahub Sync is the actor of the previous sentence)
3. You -> review, choose
4. A team -> has to find / has to show
5. In version 2, the list -> appeared (terminal)
6. the changes applied -> could differ
7. the plan -> is saved; the apply -> writes
8. A plan -> is identified
9. Applying a plan -> writes (gerund subject, OK: names an action)
10. `apply` -> does not read / does not calculate
11. It -> refuses
12. The changes you review -> reach Infrahub
13. A plan -> lists
14. Deletes -> (list item, A plan lists)
15. an apply -> never runs
16. A source record -> is left out (passive, actor is the plan; the next sentence names it)
17. Records that depend -> are left out
18. `sync` -> creates / applies
19. You -> create / review / apply (table)
20. A schedule -> writes / opens
21. The team -> reviews
22. Create, review and apply a plan (imperative, reader)
23. Sync in one step (imperative)
24. you -> have reviewed, trust
25. Infrahub Sync -> has (no approval step)
26. you/the reader -> use a schedule
27. the schedule -> sends
28. the team -> reviews and merges
29. a sync in one step -> leaves out / stops / writes nothing
30. A scheduled sync -> cannot be verified (passive property)
31. Infrahub Sync -> saves
32. you -> can read
33. (imperative) see Review the plan

## Verb walk (8 non-technical verbs or expressions)

- calculates (literal)
- is identified by a checksum (literal)
- refuses (the service rejects; literal)
- reach (changes reach Infrahub: figurative-light, kept; means 'are written to')
- left out (product term, defined on the page)
- stops after the plan (literal)
- starts a sync at fixed times (literal)
- Where to go next (heading)

## Naturalness read and absence questions

Read continuously. The two TODO-marked paragraphs state sourced-from-plan reasoning; the situation paragraph names the change-process situation and the version 2 difference. The opening says what a plan is and what the reader does, not 'use'. The table lets a reader rule out a way: the one-step way has no pre-write reviewer, the Proposed Change way is scheduled-only. No rewrite needed for the actor rule. One sentence changed after the walk: 'A scheduled sync with branch review cannot be verified or applied in Infrahub Sync' (the draft said 'and cannot be... ' with 'sends' as a second actor).
