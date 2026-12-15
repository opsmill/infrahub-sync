# Checks: Plan and apply a sync (overview.mdx), revision of 2026-12-10

Method: every prose sentence of the page body (code and table cells included as prose), subject then verb, written out by reading.

## Subject walk (38 sentences, 2 rewritten)

1. A plan -> is (the list)
2. Infrahub Sync -> calculates / saves
3. You -> review / write
4. A team -> has to find / show
5. the list of changes (v2) -> appeared; was calculated
6. the changes written -> could differ
7. the plan -> is saved; an apply -> writes
8. A plan -> lists
9. An apply -> writes these
10. Infrahub -> holds; the plan -> lists
11. An apply -> never runs
12. Infrahub Sync -> did not read; the plan -> lists no deletions
13. A source record -> is left out (passive; the plan leaves it out, named in the next sentence)
14. A record that depends -> is left out
15. An apply of a plan with left-out records -> needs (confirmation)
16. A plan -> has a checksum
17. you -> apply, name
18. the apply -> refuses
19. An apply -> does not read / calculate
20. The changes -> reach
21. Infrahub Sync -> saves
22. you -> can read
23. (imperative) see
24-29. table rows: You / Nobody / Your team (reviewers); "Everything the plan lists" (what is written); "The default branch does not change" (state)
30. Create, review and apply a plan (imperative, reader)
31. Sync in one step (imperative)
32. you -> have reviewed, trust
33. A sync in one step -> asks you
34. Infrahub Sync -> has (no approval step)
35. a second person -> must review; the schedule -> sends; the team -> reviews, merges
36. Only scheduled syncs -> can do this
37. A sync in one step -> leaves out / stops / writes nothing
38. A scheduled sync -> can be set; cannot be verified (passive property, no actor needed)
Plus: A plan, a reviewed apply and a sync in one step -> work; Only a destination -> has branches; a sync in one step -> asks; the Sync API -> refuses.

Rewritten: "A plan has a checksum. When you apply..." (old "A plan is identified by a checksum" hid the actor); "creates and updates ... An apply writes these" (old "Left-out records ... that are not applied" listed creates as not applied).

## Verb walk (9 non-technical verbs, 0 replaced)

- calculates (literal); saves (literal); refuses (the Sync API rejects the request; literal)
- reach ("the changes reach the destination": means are written to; kept, literal enough)
- left out (defined term on the page)
- stops after the plan (literal)
- sends the changes to Infrahub (literal: creates a branch and a Proposed Change)
- holds ("Infrahub holds a node": the node exists in Infrahub; matches product usage)
- depends on (literal, required relationship)

## Naturalness read and absence questions

Read continuously. The opening says what a plan is, not "use". The situation section names the change-process situation and the version 2 difference, from the plan entry. The table lets a reader rule out a way: the one-step way has no reviewer, the Proposed Change way is scheduled-only and Infrahub-only. The reader can decide which page to open after reading it. Sections open differently (definition, situation, list, rule, table). No rewrite needed.
