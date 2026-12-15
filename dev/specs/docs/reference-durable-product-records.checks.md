# Checks: Durable product records

Scope: the new customer sections (opening, What Infrahub Sync stores, How long, What Infrahub Sync hides, Who can read it, Limits, Databases that an earlier build created, Configuration registry, Finding codes). The internal sections are carried over and marked with a TODO; they were not rewritten.

## Subject walk (sentence: subject, verb, can it act?)

1. Infrahub Sync stores: yes.
2. A run's phase, outcome and results stay readable: yes (state).
3. The record does not depend: yes.
4. The Sync API and the worker are: yes.
5. The CLI and the Python client read: yes.
6. Infrahub Sync does not delete: yes.
7. No setting sets: rewritten from "no setting changes"; a setting sets a period: yes.
8. Cancelling a run does not delete it: gerund subject, yes.
9. A destination check is removed: passive, actor is Infrahub Sync, stated in the next sentence; yes.
10. A check that no worker claimed ... is removed: passive, same.
11. Infrahub Sync removes it: yes.
12. A deleted schedule keeps its row: yes.
13. Deleting a stored credential removes: yes.
14. Prefect keeps: yes.
15. The Sync record ... remain readable: yes.
16. Infrahub Sync replaces: yes.
17. A value shorter than six characters is not replaced: yes.
18. The replacement applies: yes.
19. It does not apply: yes.
20. Those internal files hold: yes.
21. Every signed-in account can read: yes.
22. No account can read: yes.
23. The worker account reads none; it calls: yes.
24. An internal checkpoint is in no list: yes.
25. The route refuses it: yes.
26. Infrahub Sync does not encrypt: yes.
27. Whoever can read ... reads: yes.
28. A saved plan is stored: passive, plan stage named next.
29. A plan ... is refused: passive; the plan stage refuses (stated).
30. The number ... is not known: yes.
31. Infrahub Sync does not upgrade: yes.
32. The service refuses to start; its message names: yes.
33. Infrahub Sync keeps: yes.
34. A version holds: yes.
35. Registration validates: yes.
36. A refused file creates no version: yes.
37. `validate` checks: yes.
38. A version ... can report: yes.
39. A sync configuration ... returns one finding: yes.
40. A finding has: yes.
41. The code is: yes.
42. An error prevents; a warning records: yes.
43. The first to judge reports: yes.
44. Validation messages explains: a page explaining is the failure the skill names ("This page explains"); kept because the link text names the page, but see the verb walk.
45. `destination-branch-unsupported` means: yes.
46. A sync configuration ... is not judged: yes.
47. Parsing refuses: yes.

Count: 47 sentences listed; 1 flagged (44), 1 rewritten (7).

## Verb walk (non-technical verbs)

keeps (stored data), holds (contains), hides (title: replaces), looks like (names of variables), releases (the Sync API hands a value to a run; product term), refuses (technical), limit (access): 7 listed; none carries a metaphor that changes meaning. "Hides" in the heading is the reader's word for replacement; the body says "replaces".

## Checks by name

- rumdl: no issues.
- Vale: 0 errors, 2 sentence-case warnings on headings that contain the product name.
- Docs build: SUCCESS, no broken links.
- Tests that read the page: 167 passed (tests/test_service_storage_docs.py, test_validation_core.py, test_schema_validation.py, test_warnings.py).
- Code verification: retention (no DELETE of runs or artifacts), seven-day check removal, redaction scope and six-character minimum, route permissions and the worker's three routes, internal artifact visibility, earlier-database refusal, destination-branch-unsupported: see the outline for file and line.
