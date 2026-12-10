# Checks: Choose an adapter (round 2)

Page: docs/docs/integrations/overview.mdx. 36 sentences in prose outside code, plus 11 table rows read as prose (cells checked for header and value).

## Subject walk (subject -> verb, can the subject perform it)

1. An adapter -> is (definition)
2. A source adapter -> reads, passes (yes)
3. a destination adapter -> writes (yes)
4. Each sync configuration -> names (a file names; kept)
5. a team -> registers (yes)
6. Each -> has (property)
7. you -> plan, review, apply (reader)
8. (imperative) Choose -> reader
9. Registration -> refuses (an action of the Sync API; as on the credentials page, kept)
10. each adapter -> declares (a declaration file states; kept)
11. (imperative) Answer
12. Is there an adapter -> question
13. It -> is written, handles (yes)
14. Does your system have ... the API -> meets (yes)
15. (imperative) Choose
16. [Sync from a system ...] -> describes (link text of a page; kept)
17. (imperative) Build
18. Every adapter in the table -> reads (yes)
19. The roles column -> says (a column states; kept)
20. registration -> refuses (as 9)
21. [Store source credentials] -> lists (page link)
22. A sync configuration -> holds (property)
23. each block -> names
24. a Credential Manager or an administrator -> creates
25. Infrahub Sync -> includes (yes)
26. The list of maintained adapters -> is (state)
27. a start -> installs (the Sync API installs at start; "a start installs nothing" means the start of the Sync API: rewritten "the Sync API installs no other adapter when it starts")
28. An Adapter Manager or an administrator -> installs
29. A Git tag -> identifies (yes)
30. The IP Fabric adapter -> needs (an adapter needs a package index; yes, a dependency)
31. [Install and manage adapters] -> describes; [IP Fabric] -> names (page link text)
32. The Generic REST API adapter -> sends, reads, follows (yes)
33. a system -> splits, gives (kept)
34. The adapter -> reads (yes)
35. the API -> returns, accepts, has (yes)
36. PeeringDB, LibreNMS, Observium and Device42 -> have no adapter (yes)
37. [Example mappings] -> has (page)
38. A system -> fails (a system fails a condition; kept)
39. An adapter -> is (definition)
40. An Adapter Manager or an administrator -> installs
41. [Build an adapter] -> describes
42. A sync configuration -> can name
43. the declaration -> contains
44. Peering Manager -> can have the role
45. [Write to Peering Manager] -> describes
46. [Map NetBox ...] and [Build inventory ...] -> are guides (link text)

Total 46 subjects listed. Rewritten after the walk: 1 (27), applied in the page: "so the Sync API installs no other adapter when it starts".

## Verb walk (non-technical verbs and expressions)

1. "connects to one system" -> literal (network connection)
2. "passes them to the mapping" -> data handoff; kept, product term
3. "keeps data in several systems" -> literal (stores)
4. "Choose" -> literal
5. "a start installs" -> shorthand for the start of the Sync API; replaced by "the Sync API installs no other adapter when it starts".
6. "reads nested data", "handles" -> literal; "handles its authentication" kept (sends the authentication its API requires)
7. "describes the check" -> literal (earlier "walks through" already replaced)
8. "refuses" -> literal
9. "follows no link" -> literal (HTTP link)
10. "splits its records into pages" -> literal
11. "fails a condition" -> literal
12. "identifies" a version -> literal
13. "declares" a setting -> literal (manifest field)
14. "name" a credential -> literal
15. "read the declaration" -> literal

Replaced: 1 (5).
