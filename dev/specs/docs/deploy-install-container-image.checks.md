# Checks: Container image

Page: docs/docs/deploy/install/container-image.mdx. Length: 190 lines before this round, 197 after. TODO count: 2 (both kept; neither can be resolved from the code).

This list covers every sentence of the whole page, not only the sentences that changed, because the earlier round's list covered 22 subjects and the page now has more sentences, tables and cells.

## Subject walk (subject -> verb)

Opening
1. Every part -> runs (the part runs the image; yes)
2. The Sync API -> serves (yes; `Dockerfile` 177)
3. You -> approve, pin (reader)
4. That approval -> covers (yes)
5. (Imperative) Look here -> reader

Pull the image
6. OpsMill -> publishes (yes)
7. You -> can pull (reader)
8. A tag (in the table) -> names, points (a tag names a release; yes)
9. A tag -> is the bare version (state)
10. Publishing a pre-release -> never changes (an action that can change `latest`; yes; `workflow-publish.yml` 132-172)
11. (Imperative) Pin -> reader
12. A tag -> points (state), the containers -> run (yes)
13. (Imperative) Use `latest` -> reader
14. The release workflow -> builds, runs (yes); it -> applies, signs, attaches (yes)

Supported platforms
15. Each tag -> is one multi-platform image (state)
16. Docker -> pulls (yes)
17. The linked page -> lists (a page lists; a plain list statement, kept: it names where the list is)

Choose an image
18. Every service -> runs (yes)
19. `VERSION`, `INFRAHUB_SYNC_DOCKER_IMAGE` -> default (settings default; yes)
20. (Imperative) To run another release ... set -> reader
21. Compose -> recreates (yes)
22. `up` -> stops (yes)
23. (Imperative) Check, run -> reader
24. A Compose file -> can define (a file defines services; yes)
25. (Imperative) Fetch -> reader

Start each part
26. The image -> starts (yes)
27. Each other part -> is a command that you give (state)
28. (Imperative) Replace -> reader
29. Table: the Sync API -> serves (yes); the Prefect server -> serves (yes); the worker -> runs (yes); the deployment job -> applies (yes); the bootstrap job -> creates, applies, records (yes); the CLI -> runs a command (a part cannot run a command by itself; the line reads "Runs an `infrahub-sync` command" and the subject is the command in the same row; kept); Python -> runs (same)
30. Each command -> reads (yes), commands -> need (state)
31. The linked page -> lists (see 17)
32. The Sync API and the worker -> refuse to start (yes; `service/start_check.py` 1-8)
33. A `command` -> keeps, replaces (yes; `Dockerfile` 189-193)
34. The Helm chart -> starts (yes)
35. (Imperative) see -> reader

Paths
36. The image -> runs as the user (yes)
37. The interpreter and the installed software -> belong, cannot be written to (state)
38. (Imperative) Mount -> reader
39. Each mount -> must be owned (state)
40. A `--tmpfs` mount -> takes its own ownership, the owner is root (state)
41. (Imperative) set -> reader
42. A named volume or a bind mount -> needs (state)

Prefect API authentication
43. The Prefect server -> requires (yes)
44. A caller that can create a deployment -> decides what the worker runs (yes)
45. The Sync API, the worker and the start-up jobs -> present (yes)
46. The `cli` service -> does not receive (state)
47. Only the health and readiness checks -> answer (yes)
48. The worker -> starts, marks (yes)
49. The default installation -> serves no UI, does not publish (yes)

Adapters
50. The image -> holds (yes)
51. It -> stays (state)
52. An Adapter Manager or an administrator -> installs (yes)
53. For the adapters ... the source is (state); the tag of a version is (state)
54. The Sync API -> reads (yes)
55. Each worker -> installs (yes)
56. The image -> holds (yes)
57. The linked page -> describes (a page describes; kept like 17)

Labels
58. The release workflow -> sets (yes)
59. Table cells -> values (data)

Verify
60. The release workflow -> signs (yes)
61. The signature -> uses no key, is bound (state)
62. The workflow -> attaches (yes)
63. They -> list (the bills list software; yes)
64. They -> do not list (yes)
65. (Imperative) Check -> reader (twice)
66. Each command -> exits (yes)
67. Cosign -> reads (yes)
68. The release notes -> name, repeat (a document names an image; yes)

Count: 68 subjects listed, 0 rewritten in this round beyond those fixed during drafting (4 rewritten before this list: "This page gives", "A pre-release never changes", "A tag that moves changes", "A Compose file ... can expect").

## Verb walk (non-technical verbs and expressions)

1. "Look here for": literal (points the reader to the page).
2. "names" (a tag names a release): literal; the registry term.
3. "points to" (a tag points to a release): the registry term for the target of a tag; kept. The earlier "moves" was replaced.
4. "approve and pin": the reader's terms for accepting an image and fixing its version; literal.
5. "covers" (an approval covers each part): literal.
6. "applies a tag": Docker term; literal.
7. "recreates": Compose term.
8. "refuse to start": the word that the logs and `start_check.py` use.
9. "takes its own ownership": mount behaviour; literal.
10. "marks ... as Crashed": the Prefect state name.
11. "present" (a credential): literal.
12. "answer" (health checks answer): literal.
13. "trace it to its release": the labels name the release and the commit; literal.
14. "bound to the release workflow": the signature names the workflow identity; literal.

Count: 14 listed, 1 replaced in this round ("moves" to "points to"), 1 replaced ("arrives owned by root" to "the owner is root unless you set it").

## Naturalness read

Read the page through once after the edits. The table with three columns for "Start each part" reads as a reference; the sentences around it are plain. No section repeats the opening of another.

## Mechanical checks

- `uv run rumdl check`: 0 issues on the page.
- `vale`: 0 errors, 0 warnings, 0 suggestions.
- Manual word check for `simple`, `simply`, `easy`, `easily`, `just` on the changed lines: 0 matches.
- Docs build: see the final report.
