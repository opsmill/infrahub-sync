# Checks: Protect stored credentials and secrets

Page: `docs/docs/deploy/security/secrets.mdx`, second pass. The walks cover every prose sentence of the page, not only the rewritten ones: 64 sentences outside tables and code, and the 6 rows of the table.

## Subject walk (subject -> verb)

Opening
1. Infrahub Sync -> stores (yes)
2. No password or token -> appears (yes)
3. a configuration -> named (yes; rewritten from "the token settings of a configuration named", whose subject could not name)
4. Access to all the stored values -> depends (state; yes)
5. This page -> lists (a page lists; kept, definition of content)
6. Read it (reader, imperative)

Where the values are kept
7. An administrator or a Credential Manager -> stores (yes)
8. The Sync API -> encrypts (yes)
9. A sync configuration -> names, holds (yes)
10. Only `sync-api` -> holds (yes)
11. The `worker` account -> is, receives (yes)
12. No role -> lets (a role grants a permission; kept, the product's wording)
13. The administrator level -> does not (same)
14. To create, change and delete stored credentials, see (reader)

The encryption key
15. `INFRAHUB_SYNC_ENCRYPTION_KEY` -> is (definition)
16. Generate (reader)
17. Keep (reader)
18. A copy of the database -> reveals (yes)
19. a restored database -> is of no use (state)
20. Changing the key -> is not supported (state)

If you lose the key
21. Start (reader)
22. `credentials list` and `credentials show` -> keep working (yes)
23. they -> read (yes)
24. A stage -> fails (yes; a stage is the product's unit of a run)
25. A Credential Manager or an administrator -> enters (yes)
26. Run (reader)
27. No sync configuration -> is registered again (state)

The worker token
28. The workers -> read (yes)
29. Set (reader)
30. It (the token) -> has, does not start, is neither (yes)
31. every run that it takes -> fails (yes; rewritten from "A worker ... fails every run")
32. The `worker` account -> has, cannot sign in, is, holds (yes)
33. It -> can call (yes)
34. the Sync API -> refuses (yes; rewritten from "every other route refuses it")
35. A worker -> receives, holds, sends (yes)
36. A caller that holds only the worker token -> receives (yes)
37. An apply, a verify and a resume -> get (yes; stages)
38. The worker routes -> are listed (state)
39. One worker -> cannot be revoked (state)
40. Edit it (reader)
41. Edit, run (reader); `docker compose up -d --wait` -> recreates (a command recreates containers; kept)
42. `docker compose restart` -> keeps (command; kept, from the configure page)
43. change, restart (reader); `helm upgrade` -> replaces (command; kept, from the configure page)

The worker's requests
44. A worker -> asks (yes)
45. the answer -> holds (yes)
46. the worker -> sends (yes)
47. The worker routes -> are, answer (yes)
48. Keep (reader)
49. A worker -> can use; it -> trusts (yes)
50. the request -> is (state)
51. set (reader)
52. The Ingress and the Gateway API route -> send (yes; rewritten from "point at")
53. the Sync API -> answers (yes; rewritten from "a host name ... answers")

The files
54. The key and the token -> are (state)
55. they -> are in `.env`, which holds (yes)
56. they -> are keys; the Secret -> names (yes)
57. Each key -> is (state)
58. Keep (reader)
59. Never load (reader)

Logs and saved plans
60. Infrahub Sync -> replaces (yes)
61. A value -> is not replaced, appears (yes)
62. The run bundle -> holds; it -> is stored (yes)
63. Infrahub Sync -> serves (yes; rewritten from "no request reads it")
64. The Sync API -> serves (the artifacts; yes)

Table rows
T1. A Credential Manager or an administrator -> runs; No service -> is recreated; the next stage -> uses (yes)
T2. (fragment) Not supported
T3. (imperative) Edit
T4. (imperative) Edit
T5. (imperative) Use
T6. No procedure -> exists (yes)

Count: 64 sentences and 6 table rows listed; 5 sentences rewritten (3, 31, 34, 52 and 53 as one change, 63).

## Verb walk

1. "protect" in "Two values protect all the stored values" -> replaced by "Access ... depends on" (the values do not act on others).
2. "named" (a configuration named environment variables) -> literal.
3. "stores" -> literal (the product's term).
4. "keeps working" -> literal.
5. "reveals" (a copy reveals no value) -> literal.
6. "fails" (a stage, a run) -> product term.
7. "refuses" -> product term, used on the configure page and in the HTTP API reference.
8. "answer" (the Sync API answers the route) -> HTTP term.
9. "trusts" (a worker trusts certificates) -> term of the configure page and the private CA page.
10. "point at" -> replaced by "send every path ... to".
11. "put TLS in front of the port" -> network term; kept.
12. "holds" (the answer holds the values; the account holds no role) -> literal enough; the HTTP reference and the roles page use it.
13. "depends on" -> literal.
14. "hidden" in the last heading -> kept; the plan names the section "What is hidden".
15. "lose" (lose the key) -> literal.
16. "lines" (the key and the token are lines of the file) -> literal.
17. "serves" (Infrahub Sync serves an artifact to a client) -> term of the durable records page.

Count: 17 listed, 2 replaced (1 and 10).

## Naturalness read

Read once from the opening to the related pages. The two Compose and Kubernetes sections open with what the request is, the worker-token section with the definition of the token. No finding.

## Mechanical checks

rumdl: 0 issues. Vale: 0 errors, 0 warnings. Word grep (simple, simply, easy, easily, just): 0 matches. Docs build: SUCCESS.
