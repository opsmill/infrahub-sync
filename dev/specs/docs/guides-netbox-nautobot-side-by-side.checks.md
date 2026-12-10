# Checks: Run Infrahub alongside NetBox or Nautobot

Page: docs/docs/guides/netbox-nautobot-side-by-side.mdx. Prose sentences outside code and tables: 27 listed below, plus the 3 table rows read as prose.

## Subject walk (subject -> verb, can the subject perform it)

1. Running Infrahub next to NetBox or Nautobot -> is (a state; definition of a stage)
2. One team -> is ready (yes)
3. other teams, scripts or pipelines -> read (yes)
4. Another team -> relies, evaluates (yes)
5. every script -> queries, reconciles (yes)
6. Infrahub -> holds (yes)
7. you -> decide (reader)
8. Some teams -> keep (yes)
9. Two rules -> decide how to split (rules do not decide; rewritten, rewrite 1)
10. The NetBox and Nautobot adapters -> declare (yes)
11. a sync -> copies (yes)
12. a node that matches a source record -> is overwritten (passive; Infrahub Sync overwrites; kept, the actor is stated in the clause "at every sync")
13. an edit made in Infrahub -> is replaced (passive, the sync replaces; kept)
14. Infrahub Sync -> does not write (yes)
15. Choose -> imperative
16. The mapping -> names (a file part names models; kept)
17. Keep -> imperative
18. Nodes -> stay (yes)
19. the plan -> lists (yes)
20. an apply -> does not apply a deletion (the apply step; yes)
21. Some NetBox and Nautobot features -> have no equivalent (yes)
22. These two -> decide (two features cannot decide; rewritten, rewrite 2)
23. Infrahub -> has no view, calculates (yes)
24. Keep, leave, model -> imperatives
25. Query -> imperative
26. [the guide] -> lists (page; link text)
27. Choose, Map, Start -> imperatives; [Create, review ...] -> imperative
28. The sync -> can stay (yes)
29. Move -> imperative; the workflows -> have been replaced (passive); your pipelines -> read; the split -> has stopped changing (yes)
30. [Migrate guide] -> describes (page)

Rewrites after the walk: 2 (9, 22).

1. "Two rules decide how to split the data." -> "Two rules apply when you split the data."
2. "These two decide which models stay in NetBox or Nautobot:" -> "Check these two before you decide which models stay in NetBox or Nautobot:"

## Verb walk (non-technical verbs and expressions)

1. "next to" -> figurative location; kept in the title wording "alongside" (the plan's title); literal sense: at the same time
2. "stage of adoption" -> figurative; kept, the plan says "a normal stage"
3. "ready to use" -> literal
4. "relies on" -> common; literal sense (depends on)
5. "reconciles the differences" -> network and data term; kept
6. "mirrors the source" -> figurative; replaced: "holds a copy of the source data"
7. "copies data one way" -> literal
8. "overwritten" -> literal
9. "stay in Infrahub" -> literal (remain stored)
10. "model" (verb) -> product term
11. "keep direct edits out of the models" -> figurative; replaced: "make no direct edits in Infrahub to the models"
12. "stopped changing" -> literal
13. "split" -> literal (ownership divided)

Replaced: 2 (6, 11), applied in the file.
