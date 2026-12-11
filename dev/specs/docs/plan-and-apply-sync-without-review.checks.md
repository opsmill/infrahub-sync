# Checks: Sync without a review step (sync-without-review.mdx)

Method: every prose sentence of the revised page, in order, subject then verb; code blocks, commands and comments excluded. Done by reading, not by grep. Revision of 2026-12-10.

## Subject walk (62 sentences, 8 rewritten)

1. A one-step sync -> creates and applies
2. it -> skips (the review)
3. It -> asks / saves / runs / stops
4. A one-step sync -> creates and updates
5. The plan -> can list; no sync -> applies
6. (imperative) Sync in one step
7. A one-step sync -> does not apply; it -> creates
8. (imperative) create, review and apply
9. (imperative) select
10. (imperative) choose, select
11. The dialog -> offers
12. (imperative) select
13. `sync` -> waits
14. `--no-wait` -> returns
15. (imperative) See the CLI reference
16. `sync` (Python client) -> raises
17. (imperative) See
18. The Sync API -> answers
19. it -> answers 409
20. (imperative) To set ..., see. FIXED: was "Call the Sync HTTP API shows" (a page as subject)
21. The branch -> is
22. it -> is (the branch of the request)
23. Only an Infrahub destination -> has branches
24. (imperative) send; the Sync API -> refuses
25. FIXED: Nobody -> reviews; the confirmation -> is. Was "A one-step sync has no reviewed plan to stop a write"
26. `sync` -> asks
27. (imperative) Answer
28. FIXED: `sync` -> sends, prints, exits. Was "Any other answer sends nothing"
29. the question -> names
30. (imperative) pass
31. `sync` -> sends, prints, exits
32. The web interface -> asks / enables
33. The Python client and the HTTP API -> ask nothing; `confirm_writes` -> is
34. The worker -> reads, creates, saves
35. the sync -> stops
36. the worker -> runs
37. FIXED: When a check fails, the sync -> ends. Was "a failed check ends the sync"
38. the worker -> writes
39. FIXED: the CLI -> prints. Was "A finished sync prints"
40. you -> land
41. (imperative) Read
42. FIXED: (imperative) For its output, see. Was "Review the plan describes the output"
43. the sync -> stops and writes nothing
44. Its phase / its outcome -> is
45. the CLI -> exits and prints
46. No option of `sync` -> skips
47. (imperative) Choose
48. (imperative) Review, apply
49. (imperative) give; `apply` -> refuses
50. FIXED: (imperative) For the review, see. Was "... describes the review"
51. (imperative) Fix, start
52. The new sync -> writes
53. The run page -> does not offer
54. `sync` -> prints
55. The failure record -> holds
56. FIXED: (imperative) To read the message, see. Was "Find why ... shows where"
57. A failure -> leaves (a condition leaving the destination unchanged: stated as a state)
58-61. Related list: imperative or "when ..." clauses, subjects are the reader or the sync
62. Its phase / its outcome -> is

## Verb walk (11 non-technical verbs or expressions)

- skips (the review): literal, the step does not happen
- stops (after its plan): literal, the run ends there
- sends (the run): literal, the CLI submits a request
- land (on the page of the run): checked, replaced "opens" with the reader as subject; literal movement of the browser view, kept
- leaves out (records): the product's own term (vocabulary list)
- offers (an option): the dialog shows the option; literal
- ends (before anything is written): literal
- exits (with the code): literal
- raises (an error): Python term
- refuses: the product's own term
- lists (deletions): the product's term

None replaced.

## Naturalness read and absence questions

Read continuously. Sections open differently (situation, instruction, behavior, prompt text). Absence questions: the page names the situation (TODO-marked because only an earlier tutorial states it), every `##` and tab opener says what it is for, and after reading, the reader can decide whether to sync in one step, what stops a write, and what to do after a stop. The "When to sync in one step" paragraph is a labelled recommendation for the product owner.
