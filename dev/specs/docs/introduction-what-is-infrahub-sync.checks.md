# Checks: What is Infrahub Sync? (`docs/docs/readme.mdx`), round 2

## Subject walk (every sentence and list item of the page; subject / verb)

Opening
1. Infrahub Sync / loads - ok
2. You / describe, view, apply - ok
3. Choose an adapter (link text) / lists, says - a link names the page; ok
Situations
4. Four list items: the imperative "Run", "Map", "Read", "Sync" (reader as subject) - ok (4 items, 8 sentences)
5. Each sync / plans only the differences; an apply / writes only those differences - ok
6. "See ..." imperative - ok (4)
Review section
7. A sync / reads, saves - ok
8. Nothing / is written (when you create a plan on its own) - a condition; ok
9. A team that has a change process / can place its review - ok
10. The apply / writes exactly the plan; refuses to apply a plan whose checksum differs - ok (code: `flow.py` line 503)
11. A one-step sync / creates a plan and applies it; It / saves the plan - ok
12. Plan and apply a sync (link) / describes; How Infrahub Sync works (link) / describes - pages named by link text; kept
Limits
13. It (Infrahub Sync) / does not delete nodes - ok
14. a node / has no record; the plan / lists a deletion; the apply / does not run it - ok
15. It / writes to a destination other than Infrahub only for Peering Manager - ok
16. Peering Manager / can be a destination; the installed version / declares that role - ok
17. Every other adapter that OpsMill maintains / reads from its system and does not write to it - ok
18. "See Choose an adapter" imperative - ok
Interfaces
19. You / can work; All four / use the same Sync API; a sync that you start / is listed - ok
20. Ways to work (link) / says - page as subject; kept
Where to go next (10 items)
21. Try ... the NetBox demo / shows; Install Infrahub Sync / installs; Run your first sync / follows - pages as subjects of what they contain; kept
22. Choose an adapter / explains; Overview of the Mapping section / explains; Plan and apply a sync / explains; Overview of Automated syncs / explains; Sync history and recovery / explains; Guides / go through; Choose Docker Compose or Kubernetes / starts; Move from V2 to V3 / compares; Build an adapter, Script syncs ..., CLI reference / are in - ok

Count: 22 groups covering 41 sentences and list items. Rewritten after the walk: 2 (a first draft said "a person applies" without the condition "when you create a plan on its own", which made a false claim for a one-step sync; a first draft said "refuses a plan whose checksum is not the one you give it", which assumed the reader gives a checksum in every interface).

## Verb walk (non-technical verbs and expressions)

loads: literal. describe: literal. view: literal. apply: product term. lists: literal. read: literal. map: product term. plans: product term. saves: literal. place (a review between): literal, positions a step in a process. refuses: literal. go through (guides): kept, means "cover step by step". starts (a section): literal. stays in use: literal. current ("keep Infrahub current"): guide title uses it. Total 15 listed; replaced 0.

## Naturalness read

Read continuously. Sections open with a definition, a list of situations, the mechanism, a limit, a statement of options and a list. The "Where to go next" list repeats "explains" seven times, because each item says what the linked page is for; accepted.

## Mechanical

Customer-data grep: no matches. `just`, `easy`, `simple`, `easily`: see report.
