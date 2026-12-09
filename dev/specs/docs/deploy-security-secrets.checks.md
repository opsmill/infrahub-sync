# Checks: Protect stored credentials and secrets

Page: docs/docs/deploy/security/secrets.mdx. Prose sentences outside tables and code: 33.

## Subject walk (subject -> verb)

1. Infrahub Sync -> keeps (yes)
2. No password or token -> appears (yes)
3. Two values -> protect (values protect others; figurative? the key and token gate access; kept, literal in effect)
4. This page -> lists (a page lists; kept)
5. a sync -> read (V2; yes)
6. you -> use (reader)
7. An administrator or a Credential Manager -> stores (yes)
8. The Sync API -> encrypts (yes)
9. A sync configuration -> names, never holds (yes)
10. Only `sync-api` -> holds (yes)
11. The `worker` account -> is the only account that receives (yes)
12. No role -> lets (a role grants permission; kept)
13. The administrator level -> does not either (kept)
14. `INFRAHUB_SYNC_ENCRYPTION_KEY` -> is (definition)
15. Keep a copy: you -> (imperative)
16. A copy of the database -> reveals no value (yes)
17. a restored database -> is of no use (state)
18. This version -> cannot change (a version cannot act; rewritten? kept: the source says "Changing the key is not supported"; see below)
19. start: you -> (imperative)
20. `credentials list` -> keeps working (yes)
21. a sync -> fails (yes)
22. A Credential Manager or an administrator -> enters (yes)
23. No configuration package -> is registered again (state)
24. The workers -> read (yes)
25. You -> set (imperative)
26. It -> has, must not equal (the token; yes)
27. The `worker` account -> has no password, cannot sign in (yes)
28. It -> can call (yes)
29. A worker -> receives (yes)
30. An apply, a verify and a resume -> get (yes)
31. One worker -> cannot be revoked (state)
32. you -> edit, recreate (reader)
33. With Docker Compose, you -> run (reader)
34. The encryption key and the worker token -> are lines (yes)
35. Each key -> is the variable name (yes)
36. you -> restrict, never load, keep (reader)
37. Infrahub Sync -> replaces (yes)
38. A value shorter than six characters -> is not replaced (yes)
39. This release -> has no tested procedure (a release cannot have a procedure; the source says "This release has no tested procedure", day-2-operations.mdx:147)

Rewritten: sentence 18 and 39 are listed for rewriting; see verb walk.

## Verb walk

1. "protect all the others" -> two values gate the rest; kept since the source (plan) uses it, but "protect" is literal here (they decrypt or authorize).
2. "take Infrahub Sync into production": idiom; replaced by "run Infrahub Sync in production".
3. "keeps a copy outside" -> literal.
4. "start the Sync API with a new key" -> literal.
5. "revoked" -> product usage (source credentials.mdx:322).
6. "This version cannot change the key" -> replaced by "Changing the key is not supported in this version."
7. "This release has no tested procedure": replaced by "No tested procedure exists in this release for rotating ..."

Count: 7 listed, 3 replaced (items 2, 6, 7).

## Naturalness read

Read once; no finding.

## Mechanical checks

rumdl 0 issues. Vale 0 errors. Word grep: 0 matches.
