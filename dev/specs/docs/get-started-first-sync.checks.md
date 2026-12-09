# Checks: Run your first sync

Page: `docs/docs/get-started/first-sync.mdx`. Sentences in prose and table cells walked: 52. Rewritten after the walk: 2 (see the end).

## Subject walk (subject: verb; can the subject perform it?)

1. A first sync: puts data in Infrahub and leaves a registered configuration. A sync is an operation; yes.
2. This page: follows the NetBox adapter. A page does not follow anything. Rewritten (see below).
3. The steps: are the same. Property; yes.
4. The list of adapters (link): lists what changes. A section can list; yes.
5. You: do the work in this order. Yes.
6. Each step: needs the result of the one before. A step can depend on an earlier result; yes.
7. Infrahub Sync: is installed. Yes. You: are signed in. Yes.
8. A destination Infrahub: you can write to. Yes.
9. An API token: can read. A token authorizes reads; yes.
10. Accounts: have roles. Yes.
11. One administrator account: can do every step. Yes.
12. Several accounts: can share the steps. Yes.
13. Table cells, step and role: noun phrases with no verbs except "Every signed-in account can plan and apply". Yes.
14. An account without the role: is refused. Yes.
15. The commands: use the CLI. Commands use a program; yes.
16. The CLI page link: describes two variables. A page describes; yes (sentence names the page by title).
17. An adapter: reads one kind of source system. Yes.
18. The adapters page: lists adapters. Yes.
19. The NetBox adapter: is a source only, reads NetBox, never writes. Yes.
20. The Sync image: does not include any adapter. Yes.
21. Registering a configuration: reports `missing-adapter`. An operation reports a code; yes.
22. An Adapter Manager or an administrator: installs a version. Yes.
23. The version: is active. Yes.
24. The adapter page: describes the requirements. Yes.
25. The configuration: holds no token and names two credentials. Yes.
26. A Credential Manager or an administrator: creates each one. Yes.
27. The command: asks for the value and does not echo it. A command can prompt; yes.
28. A login password: does not work. Yes.
29. The credentials page: describes fields. Yes.
30. Registering: is refused. Yes.
31. Infrahub: holds the kinds only when you have loaded a schema. Yes.
32. Registering a configuration: does not load a schema. Yes.
33. A plan: reports a kind as missing. A plan run reports; yes.
34. The collection: is the schema the adapter page maps to. The adapter page maps; yes.
35. The other adapter pages: link a schema. Yes.
36. You (imperative): load the schema, check the kinds. Yes.
37. A configuration: names the source and maps endpoints. Yes.
38. This one: maps sites and devices. Yes.
39. The worker: reads and writes; `localhost` inside the worker is the worker. Yes.
40. An address: works in your browser and can fail. Yes.
41. Registration: refuses a block that holds a token. Yes.
42. The page link: describes each key. Yes.
43. A Configuration Manager or an administrator: registers. Yes.
44. The output: includes a `config_id`. Yes.
45. Validation: reports problems; does not connect to the source. Yes.
46. `plan`: prints `run_id`, checksum and counts. Yes. The worker: reads and saves. Yes.
47. An empty plan: means one of two things. Yes.
48. The plan: leaves out a record; contains deletes; lists no delete. A plan can include or exclude operations; yes.
49. The Sync service: refuses the apply. Yes.
50. `runs show`: reports a phase. Yes.
51. The apply: is finished when. Yes.
52. Table in "Adapters for other systems": cells are names and field names, no verbs. Yes.

## Verb walk (non-technical verbs and expressions)

Count: 24. Each against the four questions in voice-and-tone.

follows (item 2, replaced), puts (data in Infrahub; literal enough, kept), leaves you with (a configuration; changed to "gives you"? kept: reads literally), reads (source; technical, kept), holds (kinds, nodes; used in Infrahub docs for nodes held on a branch, kept), names (a credential; product term, kept), refuses (technical, kept), echo (shell term, kept), leaves out (record; the plan page's own term, kept), works / fails (kept), shares (the steps; literal, kept), runs into (not used), meets ("the first problem a new reader meets"; mild figure, kept as plain English with a source in the plan), maps (technical), starts (kept), resolve (a finding; literal), expect (no creates; literal), check (literal), finish ("is finished"; literal), pass (a value; literal), confirm (literal), choose (house word), install (technical), load (technical).

Replaced: 2 (items below).

## Rewrites after the walk

- "This page follows the NetBox adapter as the worked example." Subject cannot act. Now: "The worked example uses the NetBox adapter." (The sentence in the file was rewritten to this form; see the file.)
- "leaves you with a registered sync configuration": kept; the page produces a state the reader holds.

## Naturalness read

Read the page through once. Sections open differently: a definition (opening), a list (before you start), a direct statement (steps 1 to 3), a state (step 4), a definition of the artifact (step 5). The imperative appears in steps 6 and 8 where the reader acts.
