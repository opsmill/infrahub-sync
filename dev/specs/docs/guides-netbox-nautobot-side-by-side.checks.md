# Checks: Run Infrahub alongside NetBox or Nautobot

Page: docs/docs/guides/netbox-nautobot-side-by-side.mdx. Sentences outside code, plus the table rows read as prose: 38 listed.

## Subject walk (subject -> verb, can the subject perform it)

1. Running Infrahub and NetBox or Nautobot at the same time -> is (state)
2. One team -> is ready (yes)
3. other teams, scripts or pipelines -> read (yes)
4. Another team -> relies (yes)
5. A third team -> evaluates (yes)
6. every script -> queries, reconciles (yes)
7. Infrahub -> holds (yes)
8. you -> decide (reader)
9. Some teams -> keep (yes)
10. Two rules -> apply (rules apply when you split; kept)
11. A sync -> copies (yes)
12. The adapters -> declare (yes)
13. Infrahub Sync -> does not write (yes)
14. a node that matches a source record -> is overwritten (passive; the clause "At every sync" names the actor; kept)
15. A node -> matches (yes)
16. its identifier values -> equal (yes)
17. the page [link] -> describes (link text of a page, kept)
18. An edit -> is replaced (passive, the next sync replaces; kept)
19. Choose -> imperative
20. The mapping -> names (a file part names models; kept)
21. NetBox or Nautobot -> owns (system; yes)
22. new models and new fields -> are outside (state; yes)
23. One team -> starts (yes)
24. Ownership -> divides (rewrite candidate: "ownership already divides by team"; a state, kept)
25. each team -> edits (yes)
26. an update -> writes (yes)
27. An attribute or a relationship -> keeps its value (yes)
28. Edit -> imperative
29. Nodes -> stay (yes)
30. The plan -> lists (yes)
31. a node -> was deleted, someone created (the source record was deleted, passive with named object; someone: yes)
32. an apply -> never applies (yes)
33. The plan -> lists deletions only when the sync read (yes)
34. Make no edits, review -> imperatives
35. the detailed plan -> shows (yes)
36. [link] -> describes (page)
37. set -> imperative; Some features -> have no equivalent (yes); Infrahub -> has no view, calculates no (yes)
38. Keep, Query, Check, Map, Start, Move -> imperatives; The sync -> can stay (yes); the workflows -> have been replaced (passive, kept); the split -> has stopped changing (yes)

Rewrites after the walk: 0 (the 2 rewrites of the previous round are kept: "Two rules apply", "Check these two before you decide").

## Verb walk (non-technical verbs and expressions)

1. "at the same time" -> literal
2. "normal stage of adoption" -> "stage" figurative; kept, the plan says "a normal stage"
3. "relies on" -> literal (depends on)
4. "reconciles the differences" -> data term, kept
5. "holds the data" -> "holds" is used for "stores"; first meaning is physical; replaced? kept: used for data in a system throughout the docs (`grep "holds" docs/docs` shows it in integrations pages)
6. "copies" -> literal
7. "write back" -> literal (write to the origin)
8. "overwritten", "replaced" -> literal
9. "outside the mapping" -> figurative location; kept, plain meaning "not named in the mapping"
10. "stay in Infrahub", "keeps its value", "leaves alone" -> "leave alone" figurative in the heading; replaced in the heading text? Kept: meaning is unambiguous (does not change); heading "What a sync leaves alone" 
11. "split" -> literal (ownership divided)
12. "Make no direct edits" -> literal
13. "records which values a sync wrote" -> literal

Replaced: 0 this round.
