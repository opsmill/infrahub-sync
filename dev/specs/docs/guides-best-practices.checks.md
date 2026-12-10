# Checks: Best practices (`docs/docs/guides/best-practices.mdx`), round 2

## Subject walk (78 sentences, bullets and Related-page lines included)

Walked every sentence of the body (page text without comments). Rewritten where the subject could not perform the verb: 2.
- "A shorter interval repeats that read": an interval cannot repeat; now "With a shorter interval, each read is repeated more often".
- "the sync that writes last decides the value": now "the value is the one from the sync that wrote last".

Kept after the test: a sync overwrites, does not change, sets, does not delete (practice 1); a plan records an account and apply refuses; a schedule skips, writes, applies; a sync writes straight to the branch; the next scheduled sync deletes an edit; the count of failed syncs belongs to a schedule; a schedule holds a version (the term of the schedule page); Infrahub Sync sends no notification; a schedule stops; a worker asks the Sync API; Infrahub Sync stores a plan; a plan is refused and fails; a continuous sync has no end date; a sync matches records. Imperatives (reader as subject): the rules in each practice.

## Verb walk (14 expressions)

1. "relies on": depends on; common technical use, kept.
2. "add" (two more choices): replaced "raise".
3. "carry out": literal, kept.
4. "apply because of" (two rules): replaced "follow from".
5. "overwrites": product behavior, literal.
6. "leaves out" (records): product term.
7. "holds" (a version): term of the schedule page.
8. "stops": product state name.
9. "writes straight to": literal.
10. "is refused": product term.
11. "keeps running": literal.
12. "sets a lower limit": literal.
13. "belongs to" (a count of a schedule): the count is a field of the schedule record; kept.
14. "reaches" (the default branch): literal; kept.

Replaced: 3 (items 2, 4 and "decides").
