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
