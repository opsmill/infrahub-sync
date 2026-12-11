# Checks: How Infrahub Sync works (`docs/docs/introduction/how-it-works.mdx`)

Subject walk, then verb walk. After the walk, two subjects were found that could not act and were rewritten (marked REWRITTEN).

## Subject walk (subject | verb)

1. A sync | reads, compares, saves
2. Nothing | is written (actor stated in sentence 3)
3. Applying | writes
4. the changes a person reviewed | are the changes written (state)
5. Below, you | find (REWRITTEN: was "This page names ... and follows")
6. (imperative) you | read Architecture; choose how your team reviews
7. A sync configuration | names
8. A configuration | holds no credential value; names
9. the Sync API | holds
10. You | register
11. A registered version | never changes (state)
12. you | edit, register
13. every sync | runs
14. The worker | reads, saves
15. The plan | lists
16. A record | cannot be written (state)
17. The plan | includes (REWRITTEN: was "covers")
18. A person | reads
19. Any signed-in account | can plan, review, apply
20. one person | can do
21. one account | plans; another reviews and applies
22. a second person | must review
23. a schedule | can write, open
24. Verify | runs
25. It | records no decision
26. the decision to write | is the apply (state)
27. Apply | writes
28. It | does not read
29. It | does read, refuses
30. apply | asks
31. Each sync | is recorded (the Sync API records it, stated under Run)
32. The run | holds
33. it | is the record that the commands show (state)
34. `sync` | plans and applies
35. you | confirm
36. the run | stops
37. A schedule | starts
38. Infrahub Sync | computes
39. (imperative) you | set `order`
40. Each sync | reads
41. a schema change | needs no extra step (state)
42. the sync | stops
43. A plan | records
44. apply | never executes
45. A write that stops | leaves earlier changes written
46. nothing | is rolled back (state)
47. the failed change | is known not to have written (state)
48. the run | ends; cannot be resumed
49. (imperative) you | remove, create
50. The new plan | compares
51. it | contains
52. Infrahub Sync | cannot tell (the source's own wording, running-a-sync.mdx:751)
53. the worker | stopped
54. the run | ends
55. a `verify` | passes
56. you | resume
57. Infrahub Sync | applies
58. the Sync API | runs; verifies and resumes
59. a worker | disappears
60. (imperative) you | read Architecture
61. (imperative) you | read Ways to work
62. (imperative) you | follow Write a configuration

Count: 62 sentences or clauses. Rewritten: 3 (items 5 and 17, and the three link bullets, which had a page title as subject, are counted as one rewrite of the list: 3 total).

## Verb walk (non-technical verbs and expressions)

1. "goes through" (stages that one sync goes through): literal, passes in order.
2. "written to Infrahub" (replaced "reach Infrahub", figurative movement).
3. "stops": literal, the process ends.
4. "leaves earlier changes written": literal.
5. "rolled back": database term.
6. "decides without you": literal (Infrahub Sync computes).
7. "disappears": the source's wording (running-a-sync.mdx, automatic resume).
8. "names": the file contains a name.
9. "includes" (replaced "covers", figurative).
10. "left out": the product's term.
11. "holds": stored value; the docs use "holds" for stored values (integrations/credentials.mdx).
12. "follow" (Follow Write a configuration): the reader performs the steps of that page.
13. "starts" (starts a run): literal.
14. "refuses": a request or write is refused; used in the sources.

Count: 14 listed, 2 replaced (items 2 and 9).

## Round 3 (full pass against the code at 225d89617 and later)
Claims verified, with sources:
- Both sides read at the same time: `potenda/__init__.py:967-996` (`concurrent_load` default True; no caller sets False).
- Any signed-in account plans, reviews, applies: `account_roles.py:69-97`.
- Plan and sync read in full, apply and resume read only the destination schema: `runtime_schema/worker.py:63-65`; `reference/incremental-extraction.mdx`.
- Missing mapped kind stops plan: `runtime_schema/worker.py:235-241, 448`.
- Apply refuses a changed schema before reading the source: `service/flow.py:508-527`, `plan/errors.py:474-486`.
- Deletes recorded, never executed: `plan/derive.py:1171`, `service/flow.py:1951`.
- Left-out records: dependents left out, optional referrers kept: `plan/problems.py:674`; Dropdown reason `plan/problems.py:71`.
- Sync with left-out records stops for a person; a schedule's left-out setting can write the rest: `service/flow.py:1579-1618, 1838`; `automated-syncs/schedule.mdx:32`.
- Run phases `apply-failed`, `apply-interrupted`, `sync-interrupted`: `service/flow.py:2435-2477` (`f"{stage}-interrupted"`).
- Resume conditions: `service/service.py:187-203, 790-900`.
- Destination other than Infrahub: `runtime_schema/worker.py` `_destination_classes`; `integrations/peering-manager.mdx:11-38`.
Changed in this round: record dependents ("requires"), schedule left-out setting, apply schema refusal, Proposed Change capitalised, link texts aligned to current page titles, destination paragraph added, Peering Manager TODO resolved.
Subject walk of the sentences added or rewritten in round 3 (11): destination | is Infrahub; sentence about adapter | names; version | declares; Peering Manager | can have; page | describes (REWRITTEN below); a write to Peering Manager | has no branch; apply | stops; you | create; a plan saved before a change | is refused; schedule | has (left-out setting); schedule | starts. "This page describes" fails the actor test: rewritten to "A write to Infrahub is described here; where a write to another destination differs, the text says so" is not better, so the sentence now reads "The stages below are those of a write to Infrahub; the text says where a write to another destination differs."
Verb walk of the round 3 additions (8): "names" (literal), "declares" (literal, matches the manifest term), "stops" (literal), "refused" (literal), "decides" (replaced by "has a setting ... with the setting off ... on"), "starts" (literal), "requires" (literal), "leaves out" (product term).
