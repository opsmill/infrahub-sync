# Checks: Build an adapter

Page: `docs/docs/automate/build-an-adapter.mdx`. Walks cover the new and rewritten prose (front matter, opening, "When to build an adapter", "What you need", the pre-release bullet, the declaration bullets, the adapter-classes paragraphs, the install paragraph and bullets, the extension section, the new refusals, "Test an adapter", "Code that a registered sync does not load", "Related pages"). Code blocks and unchanged prose (project layout, `pyproject.toml`, libraries, Jinja filters, destination bullets other than the two edits) are not walked.

## Subject walk (subject: verb; verdict)

1. An adapter: is (a Python project). Definition. OK.
2. [Reader, imperative]: Build one. OK.
3. You: commit the project. OK.
4. An Adapter Manager or an administrator: installs. OK.
5. [Reader, imperative]: Check these in order. OK.
6. An adapter: exists. OK.
7. Your system: has a REST API. OK.
8. The API: meets the conditions. OK.
9. [Reader]: Write a sync configuration (x2). OK.
10. [Reader]: subclass the adapter class. OK.
11. The `peeringmanager` project: does (subclasses). OK.
12. Neither: applies. OK.
13. The Sync API: reads, checks, reads metadata, stores (kept bullet). OK.
14. Each sync worker: installs. OK.
15. No code of your project: runs. OK.
16. The Sync API: reads `pyproject.toml`. OK.
17. The worker: installs, runs no build backend, imports nothing. OK.
18. The first import of your adapter: is in a run. State. OK.
19. [Reader, list]: The `uv` program; a Git repository; an account. Noun list of prerequisites. OK.
20. Recording the repository as an adapter source: needs an administrator. A task cannot "need"; changed from the original wording, which had the Adapter Manager need `adapters install`. Rewritten as "An account ... for `adapters install`. Recording ... needs an administrator." The activity is the subject, the permission check is Infrahub's. Kept; meaning is plain.
21. A package index: holds every library. OK.
22. Sync: treats a pre-release as a version. OK.
23. `>=3.0.0a1,<4`: accepts `3.0.0a6`. A range (a specifier) accepts a version. OK.
24. A range that starts at `3.0.0`: refuses it. OK.
25. The adapter projects of OpsMill: start at `3.0.0a1`. OK.
26. An install: refuses a project. OK (Infrahub-side action).
27. `incremental_extraction`: is `true` only when. Property. OK.
28. The adapter: implements the cursor methods. OK.
29. `rules`: lists checks. OK.
30. The one rule that Sync knows: is `relative-mapping-endpoints`. OK.
31. Sync: applies the checks. OK.
32. It (the rule): refuses a mapping path. OK.
33. `request_error_modules`: lists prefixes. OK.
34. `entry`: names the classes. OK.
35. `format_version`: is `1`. OK.
36. A declaration with another value: is refused. Passive, actor is the install. OK.
37. Sync: constructs the adapter class. OK.
38. `adapter.settings`: holds the settings. OK.
39. `config.destination.settings`: holds the destination settings. OK.
40. The values released from the stored credential: are not in it. OK.
41. A source adapter: cannot read them. OK.
42. Both classes: run in the interpreter. OK.
43. [Reader, imperative]: Read a credential with `select_runtime_credential`. OK.
44. It: returns the value. OK. (reader-visible function)
45. It: reads no environment variable. OK.
46. The same: holds for an address. OK.
47. A registered sync configuration: is the only source of settings. OK.
48. Settings for transport: still come from the environment. A setting cannot "come"; written as the state; meaning plain. Kept.
49. The call: reads the environment variables first. OK.
50. An administrator: records the repository. OK.
51. The command: asks for the token without echoing it, or reads it. OK.
52. [Reader]: pass `--public`. OK.
53. The adapter source: has no token. OK.
54. A tag name: starts with a letter or a digit. OK.
55. `--check`: fetches, runs, stores nothing. OK.
56. The command: asks for confirmation. OK.
57. `--yes`: skips the question. OK.
58. The Generic REST API adapter: is not part of the Sync package. OK.
59. The Peering Manager project: subclasses; names. OK.
60. The paths: are not editable. OK.
61. The repository: is not a uv workspace. OK.
62. Both: would make the lock record an `editable` source. "Both" refers to editable path and workspace, named in the same sentence. OK.
63. An install: refuses an `editable` source. OK.
64. A project in another repository: cannot depend on a directory this way. OK.
65. It: requires its libraries. OK.
66. The deployment: reads the index. OK.
67. The install of an adapter from Git, and the `directory` source: are in the code (TODO comment). OK.
68. A project (refusals): the declaration states / a top-level module has the name / a library requires. All data conditions. OK.
69. [Reader]: Rename the package. OK.
70. A version that conflicts: gives a code. A version cannot give a code; the install does. Rewritten below.
71. The tests of an adapter: belong in the project. OK.
72. An install: does not read them. OK.
73. [Reader]: Replace the client; build; assert. OK.
74. `adapters/netbox/tests/test_netbox_incremental.py`: shows the construction. A file shows an example. OK.
75. [Reader]: Do not add `__init__.py`. OK.
76. [Reader]: Test the empty list. OK.
77. [Reader]: Assert in `adapter.load_report`. OK.
78. The read: continues with the next record. OK.
79. [Reader]: assert each cursor method. OK.
80. The adapters repository: states. A repository holds a README that states. Acceptable but literal subject is the README; kept since the repository is the source named in the page.
81. Suites: need a checkout. OK.
82. The published 3.0.0a6 wheel: predates them. A wheel predates interfaces; literal. OK.
83. [Reader]: Set `PYTHONPATH`. OK.
84. A run of a registered sync: loads one adapter code. OK.
85. It: never loads an adapter from any of these. OK.
86. A sync configuration: cannot choose the code. OK.
87. Registration: refuses `source.adapter`. OK.
88. A name with no active version: gives the finding `missing-adapter`. A name gives a finding: the check does. Rewritten below.
89. The plugin loader of the Sync package and `INFRAHUB_SYNC_ADAPTER_PATHS`: still resolve an adapter class. The environment variable does not resolve; the loader reads it. Rewritten below.
90. The Sync API and its workers: never call the loader. OK.
91. [Reader]: install it as this page describes. "this page describes" is layout-referential; rewritten below.
92. The linked page: lists the order. Link text carries the subject. OK.
93. [Related pages]: noun phrases with a colon and a verb phrase. OK.

Rewrites after the walk: items 70, 88, 89, 91 (see the page). Count: 93 entries listed, 4 rewritten.

## Verb walk (non-technical verbs and expressions, with the verdict)

1. "reaches over HTTPS" (the Sync API reaches a repository): literal network use, kept from the earlier page.
2. "split into pages": literal for an API list.
3. "builds on" was removed from the extension section.
4. "falls back" (select_runtime_credential): replaced by "reads ... first, and `settings` when none of them has a value".
5. "goes on with the next record": replaced by "continues with".
6. "take this route": replaced by "depend on a directory this way".
7. "does not hold" for a lock: replaced by "does not contain".
8. "predates": literal (the wheel was published before the interfaces).
9. "Point Python at that checkout": replaced by "Set `PYTHONPATH` to".
10. "model" (a test as a model): removed.
11. "shows the construction": literal (the file contains the code).
12. "passing silently": replaced by "instead of passing silently" kept; literal for an error not raised. Kept.
13. "subclass": technical term.
14. "ignores" (earlier draft, environment variables): replaced by "reads no environment variable".
15. "release" (a stored credential's values are "released"): Infrahub Sync's own term, used on the deployment pages.
16. "states" (a declaration states a field): used by the existing declaration text and the guide; literal (writes down).
17. "belong in the project": literal placement.
18. "a rule that Sync knows": changed from earlier idea; kept as the guide's word ("Format 1 knows"); literal enough.
19. "record" (the lock records): technical.
20. "replace the client": literal.
21. "constructs": technical.
22. "resolve" (loader resolves a class): technical term of the loader.

Verbs listed: 22; replaced: 7 (items 4, 5, 6, 7, 9, 10, 14).

## Naturalness read

Read continuously after the edits. The opening, the three-step "When to build" list and the "Code that a registered sync does not load" section differ in shape on purpose (definition, choice, product behavior). No section repeats the same opening.
