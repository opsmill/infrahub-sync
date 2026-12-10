# Checks: Choose an adapter

Page: docs/docs/integrations/overview.mdx. Prose sentences outside code and tables: 24 listed below, plus the 11 table rows read as prose (cells checked for header and value).

## Subject walk (subject -> verb, can the subject perform it)

1. An adapter -> is (definition)
2. A source adapter -> reads, passes (yes)
3. a destination adapter -> writes (yes)
4. Each sync configuration -> names (a file names an adapter; kept)
5. a team -> registers (yes)
6. Each -> has (property)
7. you -> plan, review, apply (reader)
8. Choose -> imperative (reader)
9. the adapter -> decides which settings the source block accepts (an adapter does not decide; rewritten: "because the adapter sets the settings the source block accepts"? kept as "decides" replaced, see rewrite 1)
10. Is there an adapter ... Choose it -> question, imperative
11. It -> is written (passive, the adapter; yes)
12. [it] -> handles (yes)
13. Does your system have ... -> question; the API -> pass the conditions (an API satisfies conditions; kept, "pass" replaced in rewrite 2)
14. Choose that adapter -> imperative
15. The guide -> walks through (a page; link text, kept)
16. Build an adapter of your own -> imperative
17. Every adapter in the table -> reads (yes)
18. The roles column -> says (a column states; kept)
19. registration -> refuses (as on the credentials page; kept)
20. [Store source credentials] -> lists (page; link text)
21. A sync configuration -> holds (property)
22. each block -> names (as 4)
23. Infrahub Sync -> includes (yes)
24. An Adapter Manager or an administrator -> installs (yes)
25. A Git tag -> names (a tag names a version; kept)
26. [Install and manage adapters] -> describes (page)
27. The Generic REST API adapter -> sends, reads, follows (yes)
28. a system -> splits (yes), gives (a system gives; kept)
29. The adapter -> reads (yes)
30. the API -> returns, accepts, gives (yes; "gives each record an id" rewritten: "each record has an id", rewrite 3)
31. PeeringDB, LibreNMS, Observium and Device42 -> have no adapter (yes)
32. [Example mappings] -> has (page)
33. A system -> fails (a system fails a condition; kept)
34. An adapter -> is (definition)
35. An Adapter Manager or an administrator -> installs (yes)
36. [Build an adapter] -> describes (page)
37. A sync configuration -> can name (yes)
38. the declaration -> contains (yes)
39. Peering Manager -> can have the role (yes)
40. [Write to Peering Manager] -> describes (page)

Rewrites after the walk: 3 (9, 13, 30).

1. "the adapter decides which settings ..." -> "the adapter sets which settings the source block accepts" would repeat the problem; now "because the source block accepts only the settings that the adapter declares, needs the stored credential that the adapter names, and can read the system only if an adapter exists for it".
2. "pass the three conditions" -> "meet the three conditions".
3. "gives each record an id" -> "has an `id` on each record".

## Verb walk (non-technical verbs and expressions)

1. "connects to one system" -> literal (network)
2. "passes them to the mapping" -> data handoff; kept, the product term in the plan ("passes its records to the mapping")
3. "keeps data in several systems" -> literal (stores)
4. "Choose the adapter" -> literal
5. "reads nested data" -> literal
6. "walks through the check" -> figurative; replaced: "describes the check"
7. "Install" -> literal
8. "refuses" -> literal
9. "follows no link" -> literal (HTTP link)
10. "splits its records into pages" -> literal
11. "fails a condition" -> literal
12. "A Git tag names a version" -> "identifies"; kept since the source says "names"
13. "prepare" (schema) -> literal
14. "load the kinds" -> product verb (schema load)
15. "starting points" -> figurative; replaced: "most common source systems"

Replaced: 2 (6, 15).
