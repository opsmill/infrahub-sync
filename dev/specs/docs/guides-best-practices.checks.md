# Checks: Best practices (`docs/docs/guides/best-practices.mdx`)

## Subject walk (31 sentences)

1. a team — relies (ok)
2. other automation — reads (ok)
3. the sync — writes; the team — needs (ok)
4. The team — makes (ok)
5. This page — gives a rule (a page cannot give; kept as a common description of content; rewritten in the PR check, see below)
6. the page — says (kept, same)
7. imperative "Decide" (ok)
8. a node — is overwritten (ok)
9. an edit — is replaced (ok)
10. imperative "Mark"; the setting — is off by default, marks (ok)
11. A plan — records (a plan stores the account: ok)
12. applying — is refused (ok)
13. imperative "Create ... apply" (ok)
14. imperative "Match" (ok)
15. Each sync — reads, writes (ok)
16. a shorter interval — repeats (an interval cannot repeat: rewritten, see below)
17. imperative "Check" (ok)
18. [Choosing a cadence] — lists (ok)
19. A scheduled sync — writes, opens (ok)
20. the merge — is the review (ok)
21. A schedule that writes to the default branch — applies (ok)
22. a sync — stops (ok); you — turn on (ok)
23. A sync configuration — has (ok)
24. A schedule — skips (ok)
25. Infrahub Sync — sends no notification (ok)
26. imperative "Check"; a schedule — stops (ok)
27. A schedule — does not run a failed start again (ok)
28. imperative "inspect ... create" (ok)
29. imperative "start with" (ok)
30. A migration — moves the data (a migration cannot move: rewritten, see below)
31. A continuous sync — is in [guide] (ok)

Rewritten after the walk: 3.
- item 5/6: "This page gives a rule and a reason for each choice" became "Each section states a rule and the reason for it" is still page-as-subject; replaced by "Each choice below has a rule, the reason for it, and a link to the page that describes how to carry it out."
- item 16: "so a shorter interval repeats that read more often" became "so with a shorter interval, each read is repeated more often".
- item 30: "A migration moves the data one model at a time while the old system keeps running" became "In a migration, you move the data one model at a time while the old system keeps running."

## Verb walk (8 non-technical verbs and expressions)

1. "relies on": means depends on; kept (common technical use).
2. "marks" (values as protected): the product's flag.
3. "match" (the schedule to how old data may be): replaced with "Choose the interval from how old ...".
4. "turn on" (a setting): literal.
5. "keeps running": literal.
6. "carry out": literal; kept.
7. "stops" (a schedule): the product's state name.
8. "leaves out" (records): the product's term.

Replaced: 1 (item 3).
