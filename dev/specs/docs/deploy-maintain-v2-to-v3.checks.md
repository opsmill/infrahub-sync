# Checks: Move from V2 to V3

Page: docs/docs/deploy/maintain/v2-to-v3.mdx. Old length 183 lines, new length about 205 lines. TODO count: 1 (was 2).

## Subject walk (subject -> verb), new and rewritten prose

1. A V2 sync project -> is (definition)
2. `configs convert` -> converts, prints (yes)
3. You -> install, convert, register, read (reader)
4. 3.0 -> does not use (the page states what the installation reads; it is the installation, and the verb is a state; kept)
5. The data that V2 wrote -> stays (state)
6. The V2 documentation -> stays published; you -> select (state; reader)
7. 3.0 -> is a deployment (definition)
8. The CLI -> sends (yes)
9. V2 -> read, let (yes)
10. A Credential Manager or an administrator -> stores, creates (yes)
11. Registering a file -> stores (yes)
12. `diff`, `apply`, `sync` -> computed, saved, applied (V2 commands; yes)
13. `plan`, `apply`, `sync` -> saves, writes, plans (yes)
14. A plan -> lists; applying it -> does not apply (yes)
15. A configuration -> names; each sync -> uses (yes)
16. A `store` block -> has no equivalent (state)
17. The command -> leaves out, refuses, reads (yes)
18. The `adapter:` key -> must be absent or name (property)
19. Every adapter -> needs (a requirement, state)
20. Infrahub -> is part, needs (state)
21. Converting -> needs no role (a task; state)
22. The command -> writes, never prints, never copies (yes)
23. `Credentials` -> names (report section; yes)
24. The command -> names a credential (yes)
25. A literal value -> gets a warning (the command warns; passive reading, kept)
26. `Dropped` -> lists; `Notes` -> lists (yes)
27. A group name -> becomes (the command writes it as; "becomes" is the command's own word in its note)
28. You -> answer (reader); the command -> prints (yes)
29. Each command -> asks (yes)
30. Registration -> stops (the command stops; the source word is "stops"; kept)
31. A 3.0 plan -> stops with (plan failure; the CLI prints `plan failed`; kept)
32. A prefix or an IP address -> fails (a mapped kind fails to plan; reworded to "fails this way" for the mapping; kept)
33. The worker log -> holds (yes)
34. It (the option) -> reads, maps, sets (the command; yes)
35. The command -> adds a note, changes nothing (yes)
36. The option -> reads a schema only when (property)
37. `configs check` -> reports (yes)
38. A V2 project -> converts (state; the command converts it; kept, word used by the plan)
39. Version 1.1.0 -> declares (an adapter version declares roles; yes)
40. The command -> refuses, exits (yes)
41. The first plan -> reads, can propose (the plan holds proposals; "proposes" is from the old page, kept)
42. An update -> writes, replaces (the update operation; yes)
43. A plan -> lists; applying it -> does not apply (yes)
44. `runs plan --detail` -> shows (yes)
45. A V2 cron entry -> ran (yes)
46. A schedule -> is (state)
47. `sync` -> needs, asks, prints, writes nothing, exits (yes)
48. The web interface -> refuses (yes)
49. The wrapper section rows -> unchanged; "This section" -> is for (layout-referential; kept short, it tells who the section is for)

Rewritten: 2 ("Nothing that V2 stored carries over" -> says what V2 stored; "A service runs ..." -> "3.0 is a deployment of several services").

## Verb walk, non-technical verbs and expressions

1. "converts": literal (a V2 file becomes a 3.0 file).
2. "carries over" (removed).
3. "leaves out": literal; the command's own wording in its report is "Dropped".
4. "refuses": the command's own word.
5. "takes precedence": literal.
6. "replaces ... instead of merging into it": literal, the plan's write.
7. "stops": the command's word in the old page; kept.
8. "reaches" ("whether the worker can reach each address"): literal network use.
9. "fails this way": literal.
10. "remains" ("`diff` remains as a deprecated alias"): literal.
11. "names" (a block names a credential): the product term (`credential: <name>`).

Count: 11 listed, 1 replaced ("carries over").

## Naturalness read

Read once, continuously. The table cells in "How 3.0 differs from V2" are long; kept because each cell states one difference with its source. No other finding.

## Mechanical checks

See the report: rumdl, Vale, the docs build, grep for the words `simple`, `easy`, `just`, `easily`.

## Corrections ledger

No user corrections in this session. The vocabulary file is the standing rule: "sync configuration", never "package"; "a person reviews and applies", never "approved"; "Credential Manager or administrator". Checked.
