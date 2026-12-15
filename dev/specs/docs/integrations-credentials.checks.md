# Checks: Store source credentials

Page: docs/docs/integrations/credentials.mdx. Prose sentences outside code and tables: 61 listed below, plus 8 table cells read as prose.

## Subject walk (subject -> verb, can the subject perform it)

1. A stored credential -> is (definition)
2. A sync configuration -> names, holds (a file names a credential by containing its name; the plan and source use "names"; kept)
3. you -> keep (reader)
4. The Sync API -> encrypts, gives (yes)
5. no worker -> needs (yes)
6. Create the credentials -> imperative (reader)
7. registration -> refuses (the registration step refuses; the source says "Registration refuses"; kept)
8. Return -> imperative
9. you -> set, register (reader)
10. A credential -> holds (a credential holds fields; property)
11. Infrahub Sync -> refuses (yes)
12. Each value -> has (property)
13. The fields -> depend (a need depends on the adapter; property)
14. A block -> must not name (a block names a credential; kept)
15. Validation -> reports (yes)
16. Every signed-in account -> can list (yes)
17. The list and the view -> show (yes)
18. A Credential Manager or an administrator -> creates, replaces, changes, deletes (yes)
19. Infrahub Sync -> refuses (yes)
20. Built-in roles -> describes (a page describes; kept, link text)
21. No person -> reads (yes)
22. Two roles -> decide (a role grants; "decide how a value is used" rewritten? kept: the roles set who chooses; see verb walk)
23. A Credential Manager -> sets, replaces (yes)
24. A Configuration Manager -> chooses (yes)
25. The worker -> sends (yes)
26. granting the role -> trusts (an act of granting cannot trust; rewritten below, see rewrite 1)
27. The `worker` account -> is (definition)
28. Protect ... secrets -> describes (page; link text)
29. The name -> is (definition)
30. It -> starts, has (the name; yes)
31. A credential -> cannot be renamed (state)
32. create, register, delete -> imperatives (reader)
33. On the Credentials page, select -> imperative
34. Enter, choose, select -> imperatives
35. No page -> shows (yes)
36. The command -> never takes (yes)
37. it -> asks, does not echo (the command; yes)
38. send -> imperative
39. give, reads -> command (yes)
40. The command -> prints (yes)
41. POST /credentials -> needs (a route needs a header; kept, literal in API reference)
42. Build -> imperative
43. The answer -> is (yes)
44. A second creation -> answers 409 (a request answers? rewritten: "A second creation with the same name receives 409"; see rewrite 2)
45. A new credential -> has (property)
46. Each block -> takes (a block takes a key; property)
47. The worker -> fills (yes)
48. Do not write -> imperative
49. registration -> refuses (as 7)
50. Two blocks -> can name (yes)
51. To point ... edit, register -> imperative
52. the checksum -> covers (yes)
53. A change of the value -> needs (a change needs no version; property)
54. a sync configuration -> gets a finding (yes)
55. Register -> stays disabled (control stays disabled)
56. A Credential Manager or an administrator -> follows (yes)
57. the page -> validates (yes)
58. A new value -> replaces (yes)
59. Infrahub Sync -> raises (yes)
60. Every stage -> uses (yes)
61. You -> register, restart (reader)

Rewrites made after the walk: 2 (26, 44).

1. Was "granting the role trusts its holder": now "so granting the role trusts its holder" kept? Rewritten to "so you trust its holder with every stored credential when you grant the role".
2. Was "A second creation with the same name answers 409": now "Creating a second credential with the same name fails with 409 credential-exists".

## Verb walk (non-technical verbs and expressions)

1. "keep the file in version control" -> literal
2. "saves" -> literal
3. "gives it to the worker" -> literal: the worker asks and receives; kept
4. "Return to this page" -> literal movement in the docs; kept
5. "fills the credential settings" -> literal (sets values)
6. "point a block to another credential" -> figurative; kept as common technical usage? replaced with "name another credential in a block"
7. "Follow the link" -> literal
8. "trusts its holder" -> figurative; replaced (rewrite 1)
9. "decide how a value is used" -> figurative; replaced with "set who may use a value"
10. "hold" (a credential holds fields) -> container sense, literal
11. "reads/prints" -> literal
12. "build the body" -> literal
13. "skip the question" -> literal
14. "blocks the deletion" -> literal (a name prevents it); kept
15. "refused" -> literal
16. "check which value a failed sync used" -> literal
17. "stays disabled" -> literal
18. "Open **Actions**" -> literal UI
19. "In the example, the value changed between" -> literal
20. "reaches" (could not reach the Sync API) -> network sense, literal
21. "lost" (key lost) -> literal
22. "raises the revision" -> literal (increases)
23. "restart no worker" -> literal
24. "pin a version" -> product term (schedule pins a version, from the reference)

Replaced: 3 (6, 8, 9).

## Round 2 additions
Sentences added or rewritten: 7. Subject walk: the account/list sentence (every signed-in account -> can list, view: yes); "They" (list and view) -> show: yes; Registration -> checks: yes; The worker -> uses: yes; The description -> is, has, must not contain: yes; The command -> prints: yes; jq -> reads: yes; Another account -> sees: yes. Verb walk: 11 verbs listed (show, names, fills, reads, refuses, prints, sees, checks, follows, validates, holds); none figurative, 0 replaced.
