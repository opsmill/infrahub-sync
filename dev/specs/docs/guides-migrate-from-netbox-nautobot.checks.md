# Checks: Migrate from NetBox or Nautobot

Page: docs/docs/guides/migrate-from-netbox-nautobot.mdx. Prose sentences outside code and tables: 52 listed below.

## Subject walk (subject -> verb, can the subject perform it)

1. A gradual migration -> moves (a migration moves data; the source phrase is "migrate"; kept as a process)
2. the old system -> stays (yes)
3. A team -> takes a risk (yes; the clause "that has ... reads from it" has scripts, pipelines, dashboards -> read)
4. The main risk -> is (state)
5. you -> did not map (reader)
6. you -> check (reader)
7. the workflows -> move (workflows do not move; rewritten, rewrite 1)
8. the old system -> stays (yes)
9. every script, pipeline and dashboard -> reads (yes)
10. The phases -> are (list)
11. read -> imperative
12. The data -> goes (data does not go; rewritten, rewrite 2)
13. Start -> imperative
14. [Prepare the Infrahub schema] -> lists, describes (page; link text)
15. the tutorial -> goes through (page; kept)
16. Start (phase 2) -> imperative
17. [Write a sync configuration] -> describes (page)
18. the `identifiers` -> must cover (requirement)
19. the plan -> refuses (the plan stage refuses; the source says "`plan` refuses"; kept)
20. [Destination key] -> see (imperative)
21. [Map NetBox and Nautobot data] -> describes (page)
22. Load -> imperative
23. the models -> do not reference (yes)
24. Add -> imperative
25. you -> check (reader)
26. Register, Create, Review, Apply -> imperatives (steps)
27. the sync configuration -> declares (a file declares a setting; kept)
28. that branch -> wins over `--branch` (a branch does not win; rewritten, rewrite 3)
29. Does the plan create ... -> question; the plan -> creates? (the plan lists creates; rewritten, rewrite 4)
30. Does each field hold -> yes
31. Does each relationship resolve -> yes (Infrahub Sync resolves it; kept, the source says "resolved")
32. the plan -> list (yes)
33. A plan -> lists, does not apply (a plan does not apply; rewritten, rewrite 5)
34. The apply -> writes (yes)
35. [Create, review and apply a plan] -> describes (page)
36. `infrahub-sync sync` -> is, creates, applies (yes)
37. it -> asks (the command; yes)
38. Change -> imperative (section 3 adopt)
39. Changing a mapping -> changes (act; kept)
40. It -> does not move nodes (the change; yes)
41. A prefix or address -> resolves (yes)
42. the old node -> stays (yes)
43. Create -> imperative
44. the plan -> names (yes)
45. you -> can see (reader)
46. Infrahub Sync -> does not migrate (yes)
47. wiping the destination -> discards (an act; yes)
48. the sync never owned -> owned (a sync does not own data; rewritten, rewrite 6)
49. [Run Infrahub alongside ...] -> describes (page)
50. This -> is the longest phase (yes)
51. Find, Change, Check, Retire -> imperatives
52. Every node -> is a create (yes); A later sync -> writes, reads (yes)

Rewrites after the walk: 6 (7, 12, 28, 29, 33, 48). Rewrites 1, 2 and 6 are applied below; 3, 4 and 5 are applied below too.

1. "you check each model before the workflows that use it move" -> "you check each model before you move the workflows that use it".
2. "The data goes into an Infrahub schema" -> "You load the data into an Infrahub schema".
3. "that branch wins over `--branch`" -> "Infrahub Sync writes to that branch and ignores `--branch`".
4. "Does the plan create the right kinds of node?" -> "Does the plan list creates for the right kinds of node?"
5. "A plan lists a deletion ... and does not apply it" -> "The plan lists a deletion ... and Infrahub Sync does not apply it".
6. "the Infrahub-only data that the sync never owned" -> "the data that exists only in Infrahub".

## Verb walk (non-technical verbs and expressions)

1. "moves your data" -> literal
2. "stays in production" -> literal
3. "takes a risk" -> idiom; replaced: "is at risk"? kept: reader-level plain English, meaning unambiguous
4. "drops data" -> literal sense in data work (omits); kept, source word
5. "load" -> product verb
6. "goes through the whole setup" -> figurative; replaced: "describes the whole setup"
7. "beside the old one" -> literal position; kept
8. "audit" -> literal
9. "re-point" -> technical (change a reference); kept
10. "wiping" -> literal
11. "follows the changes" -> figurative; replaced: "has the changes"
12. "read" (workflow reads Infrahub) -> literal
13. "wins" -> replaced (rewrite 3)
14. "retire" -> literal in operations
15. "decommission" -> literal
16. "beginning with" -> literal
17. "raise `--wait-timeout`" -> literal (increase)

Replaced: 3 (6, 11, 13) plus rewrites above; all applied in the file.

## Revision round: subject and verb walks (new and rewritten sentences)

Subject walk (subject -> verb; can it act?): 1 a Configuration Manager -> registers; 2 an Adapter Manager -> installs; 3 the Sync image -> does not include; 4 a Credential Manager -> stores; 5 every other account -> can create; 6 the adapter pages -> give; 7 the Nautobot adapter -> reads; 8 the fields -> must cover; 9 the plan -> refuses; 10 Infrahub Sync -> writes; 11 a plan for a missing branch -> fails; 12 the sync configuration -> declares; 13 every run -> writes; 14 the plan -> lists (x3); 15 the apply -> needs / refuses / writes; 16 you -> treat; 17 the nodes -> are; 18 the default branch -> does not change; 19 the `sync` command -> is, asks; 20 the old node -> stays; 21 Infrahub Sync -> does not move; 22 the changes -> are written (passive, actor is the schedule: kept, "so that the changes ... are written to Infrahub"); 23 the sync -> compares and writes; 24 a plan -> cannot show; 25 the run -> read; 26 a new plan -> lists; 27 a node -> is overwritten; 28 a person -> loses; 29 a schedule -> keeps running; 30 the destination -> sets; 31 the values -> stay protected; 32 the run -> continues; 33 each plan -> reads. 33 subjects, 0 rewritten after the walk (item 22 reworded earlier from "Infrahub receives").

Verb walk (non-technical verbs): holds (data in the old sense "holds data": kept, literal), takes a risk (kept), drops data (kept, literal: data is not written), stay in production (kept), loses the edit (literal), leaves out (product term), stays (old node remains: literal), covers a key (kept: names the fields in the key), reads in full (literal). 9 listed, 0 replaced.
