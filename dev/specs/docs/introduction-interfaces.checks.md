# Checks: Ways to work with Infrahub Sync (`docs/docs/introduction/interfaces.mdx`)

## Subject walk (subject | verb)

1. Infrahub Sync | has four interfaces (state)
2. All four | call
3. a sync that one of them starts | is listed (state)
4. you | do not have to choose
5. (imperative) you | choose
6. who or what starts the work | decides (REWRITTEN: was "the start decides"; "who or what" are actors that start work, the decision is the reader's: kept as the reasoning, subject is the thing that determines the choice, flagged for the audit)
7. Each person and each script | acts
8. A person | signs in
9. a script | presents
10. The Sync API | records
11. what an account can do | depends (state)
12. (imperative) you | use the web interface
13. The web interface | has pages
14. you | register, start, verify, apply, resume, cancel, withdraw, manage
15. Some pages and actions | need a role (property of a page)
16. you | may not see
17. (imperative) you | use the CLI
18. Some commands | accept
19. a script | does not parse
20. The CLI | has command groups
21. Two commands | run
22. `configs convert` | reads, writes
23. `demo prepare` | prepares
24. (imperative) you | use the Python client
25. `SyncClient` | sends, returns
26. It | registers, starts, verifies, applies, resumes, cancels, reads, manages
27. It | does not load, run
28. (imperative) you | use the HTTP API
29. The CLI, the web interface and the Python client | are clients (state)
30. Every action of the other three | goes through a request (state; actions go through)
31. (table cells) the rows | state Yes or No
32. (imperative) you | read How it works
33. (imperative) you | read Architecture
34. (imperative) you | read Manage accounts

Count: 34 sentences or clauses. Rewritten: 0 after the walk; 1 flagged (item 6).

## Verb walk

1. "starts the work": literal.
2. "acts as an account": literal role term in the Sync docs (deploy/security/accounts.mdx:5).
3. "presents a token": literal, a request carries it.
4. "goes through a request" (item 30): figurative; meaning is made by a request. Flagged.
5. "depends": state.
6. "withdraw a plan": the product's term.
7. "do not parse text": literal.
8. "call the same Sync API": literal (a request).

Count: 8 listed, 1 flagged (item 4).
