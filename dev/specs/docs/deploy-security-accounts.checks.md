# Checks: Manage accounts

Page: docs/docs/deploy/security/accounts.mdx. Old length 604 lines, new length 275 lines. TODO count: 1.

## Subject walk (subject -> verb)

1. Each person and each script -> acts as an account (the source uses the wording; kept)
2. An account -> has (yes)
3. A person -> signs in; a script -> sends (yes)
4. Infrahub Sync -> records (yes)
5. An administrator or an Account Manager -> adds, changes, removes (yes)
6. None of these changes -> edits (a change edits nothing; reads as "no change requires"; kept from the old page)
7. The environment -> defines (the settings define; yes)
8. Every signed-in account -> can view, run (yes)
9. A role -> adds (yes)
10. An account -> can hold (yes)
11. A refused request -> names (the Sync API names; the message names; kept)
12. `login` -> asks, saves (yes)
13. A session -> ends (yes)
14. The CLI and the Sync API -> refuse (yes)
15. `worker` -> receives (yes)
16. You -> create (reader)
17. The CLI -> asks (yes)
18. An administrator -> grants, lists, decides (yes)
19. Infrahub Sync -> records, changes nothing (yes)
20. An Account Manager -> knows the password (yes)
21. Infrahub Sync -> refuses, answers (yes)
22. The command -> replaces, ends, deletes, removes (yes)
23. The refusal -> gives a message (the Sync API gives; kept from the old page)
24. A deletion -> removes (an action removes; kept)
25. The web interface -> asks; the CLI -> asks (yes)
26. A new account -> has (yes)
27. A script -> sends (yes)
28. A person -> can fail (yes)

Rewritten: 0.

## Verb walk

1. "acts as": the source wording.
2. "applies from the next request": literal.
3. "stay taken" (a name): literal.
4. "end a refusal": the source wording.
5. "lift the restriction": literal.

Count: 5 listed, 0 replaced.

## Naturalness read

Read once. No finding.

## Mechanical checks

Run once for the group.

## Round 2 additions (new or changed sentences)

Subject walk, 14 sentences: (1) An account name -> has (yes). (2) Names -> are not case-sensitive (property). (3) `admin` and three others -> are reserved (yes). (4) Only an administrator -> creates (yes). (5) An administrator -> sees (yes). (6) You -> select (reader). (7) The route -> answers 201 (yes). (8) Each command -> accepts `--reason` (yes). (9) The web interface -> offers (yes). (10) The Accounts page -> lists (yes). (11) An administrator -> selects (yes). (12) The new password -> must differ (condition). (13) `accounts roles NAME` -> shows (yes). (14) A worker -> receives, reads (yes). Rewritten: 0.
Verb walk, 6 listed: sees, offers, stays, are refused, keeps, is reserved; all literal. Replaced: 0.
Naturalness read: once; no finding. File totals: 42 sentences, 11 verbs.
