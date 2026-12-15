# Checks: Create API tokens

Page: docs/docs/deploy/security/api-tokens.mdx. Prose sentences outside tables and code: 31.

## Subject walk (subject -> verb)

1. An API token -> is (definition)
2. The token -> acts (acts as an account; source accounts.mdx:359-361; kept)
3. Infrahub Sync -> records (yes)
4. The CLI, the Python client and the HTTP API -> accept (yes)
5. The web interface -> does not (accept; yes)
6. people -> sign in (yes)
7. you -> give (reader)
8. Each sync -> names the account (a sync record names its account; kept)
9. you -> delete (reader)
10. every caller -> used (before 3.0; yes)
11. A script -> must keep working (yes)
12. disabling an account -> deletes (an action deletes; the actor is the administrator; kept, source accounts.mdx:475-476)
13. You -> create, sign in (reader)
14. A new account -> has, needs (yes)
15. you -> grant (reader)
16. A date alone -> means (a value means a time; kept)
17. A date and a time -> are read (passive; actor is the page; kept)
18. The page -> shows the value (yes)
19. The value -> is gone (state)
20. you -> copy (reader)
21. `tokens create` -> prints (yes)
22. the command -> stores (yes)
23. The token -> does not expire (state)
24. Infrahub Sync -> does not show (yes)
25. you -> store (reader)
26. The CLI and the Python client -> read (yes)
27. The Python client -> takes (yes)
28. The HTTP API -> takes (yes)
29. `whoami` -> prints (yes)
30. A script -> is refused (passive; Infrahub Sync refuses; kept)
31. An administrator or an Account Manager -> views, deletes (yes)
32. The other tokens and the sessions -> keep working (yes)
33. Infrahub Sync -> refuses, deletes, records (yes)

Rewritten: 0.

## Verb walk

1. "acts as an account": the source uses it (accounts.mdx:359-361, "the account the script acts for"); literal, kept.
2. "keep working": literal.
3. "sign in as it once": product usage.
4. "stops working after that day" (source wording): literal.
5. "known to someone else": literal.
6. "give each script its own token": literal, create for.

Count: 6 listed, 0 replaced.

## Naturalness read

Read once. Several sections open with an imperative or a definition in turn; no finding.

## Mechanical checks

rumdl 0 issues. Vale 0 errors. Word grep: 0 matches.


## Revision round

Prose sentences outside tables, code and tabs headings: about 75 (opening 6, account 11, create 17, use 6, view and delete 7, other account 8, stops working 8, related 4).

Subject walk: every subject listed was checked for ability to perform its verb. Notable cases: "A token" holds, "the Sync API" reads and refuses, "the page" shows (web interface page), "the value" is gone (state), "Disabling" deletes (an action; the account is disabled by a person; kept, source accounts.mdx), "An Account Manager who creates the account" knows. Rewritten: 2 ("a role ... is refused" became "no longer applies"; "You or another person ... deleted" became "The token was deleted").

Verb walk: "acts as" (literal in this docs set), "holds" (permissions; literal), "refuses", "stops working", "keep working", "sign in as", "is gone". Replaced: 0.

Naturalness read: done once; tabs open alike by design (same task, different interface).
Mechanical: rumdl 0 issues; Vale 0 errors, 0 warnings; word grep 0 matches; docs build SUCCESS with no broken links.
