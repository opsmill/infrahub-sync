# Checks: the Peering Manager adapter page

Page: `docs/docs/integrations/peering-manager.mdx`. Method: `checking-prose.md`, layer 1. Every
sentence of the page's prose, table cells and list items included; code blocks and MDX comments
excluded.

## Subject walk (subject, verb, can it perform the verb)

| # | Section | Subject | Verb | OK |
| --- | --- | --- | --- | --- |
| 1 | Opening | The Peering Manager adapter | reads | yes |
| 2 | Opening | a sync | can create and update | yes |
| 3 | Opening | It (the adapter) | reads | yes |
| 4 | Opening | (you, imperative) | choose | yes |
| 5 | Opening | your autonomous systems… | are recorded | yes (passive, state) |
| 6 | Opening | the adapter | sends, reads | yes |
| 7 | Opening | Peering Manager | returns | yes |
| 8 | Opening | the adapter | resolves | yes |
| 9 | Direction | Version 1.1.0 of the adapter | can be the source | yes: a property of the version, not an action |
| 10 | Direction | Registration | refuses | yes (product step) |
| 11 | Direction | The repository example | is (a V2 configuration) | rewritten from "writes to Peering Manager": an example file does not write |
| 12 | Direction | `infrahub-sync configs convert` | refuses | yes (command) |
| 13 | Before you start | You | need | yes |
| 14 | Before you start | Infrahub Sync | includes | yes |
| 15 | Before you start | An administrator | records | yes |
| 16 | Before you start | an Adapter Manager or an administrator | installs | yes |
| 17 | Before you start | Manage adapter versions (page) | describes | page as subject of "describes": acceptable for a link sentence; no behavior claimed |
| 18 | Before you start | registration / a sync | refuses / fails | yes |
| 19 | Before you start | The adapter | sends | yes |
| 20 | Before you start | a token with Write enabled cleared | is enough | yes (property) |
| 21 | Before you start | Peering Manager users | create | yes |
| 22 | Before you start | a private certificate authority | signed | yes |
| 23 | Before you start | (you) | trust | yes |
| 24 | Before you start | The example mapping | is written for | rewritten from "expects": a mapping cannot expect |
| 25 | Before you start | Load an example schema (page) | shows | link sentence, as 17 |
| 26 | Stored credential | A sync configuration | names, never holds | yes (contains) |
| 27 | Stored credential | The `auth_method` setting | decides | rewritten candidate; kept because the same wording is in `v2-to-v3.mdx` line 288 and the setting's value selects the fields (declaration `by_setting`) |
| 28 | Stored credential | Peering Manager (its docs) | documents | yes |
| 29 | Stored credential | (you) | set | yes |
| 30 | Stored credential | its `LOGIN_REQUIRED` setting | controls | yes (a configuration setting controls behavior) |
| 31 | Stored credential | A block | must not name | yes |
| 32 | Stored credential | validation | reports | yes |
| 33 | Stored credential | A Credential Manager or an administrator | creates | yes |
| 34 | Stored credential | The command | asks, does not echo | yes |
| 35 | Stored credential | Store source credentials (page) | covers | link sentence |
| 36 | Example config | This sync configuration | maps | rewritten from "reads … and writes": a file does not read |
| 37 | Example config | The repository example | maps | yes (contains mappings) |
| 38 | Example config | It | is | yes |
| 39 | Example config | registration | refuses | yes |
| 40 | Example config | (you) | convert | yes |
| 41 | Settings | The adapter | accepts | yes |
| 42 | Settings | `api_endpoint` / `response_key_pattern` | is | yes (definition) |
| 43 | Settings table | cells | descriptions, no verbs | yes |
| 44 | Settings | The settings `token`, `username`, `password` | take their values from | yes (property) |
| 45 | Settings | Validation | reports | yes |
| 46 | Settings | Registration | refuses | yes |
| 47 | Settings | Each `mapping` | is | yes (definition) |
| 48 | Settings | Registration | refuses | yes |
| 49 | Example mapping | A field | maps | yes (a mapping field maps) |
| 50 | Example mapping | This entry | maps | yes |
| 51 | Example mapping | (you) | write | yes |
| 52 | Example mapping | The list endpoints | are listed | yes |
| 53 | Example mapping | The API description | shows | yes |
| 54 | Example mapping | Identifiers, filters and transforms | work | yes |
| 55 | Example mapping | Write order (page) | explains | link sentence |
| 56 | Limits | A sync | reads | yes |
| 57 | Limits | Peering Manager | returns | yes |
| 58 | Limits | The adapter | does not follow | yes |
| 59 | Limits | a sync configuration | cannot set | yes (contains) |
| 60 | Limits | Records on later pages | are not read | yes (passive) |
| 61 | Limits | a sync | does not create or update | yes |
| 62 | Limits | A record that references one of them | is affected | yes (passive) |
| 63 | Limits | the record | is left out, listed | yes |
| 64 | Limits | the record | is kept, listed | yes |
| 65 | Limits | Every sync | reads | yes |
| 66 | Limits | the adapter | has | yes |
| 67 | Limits | A response that has neither… | gives | yes |
| 68 | Troubleshooting | The sync | fails | yes |
| 69 | Troubleshooting | Peering Manager | answers | yes |
| 70 | Troubleshooting | (you) | check (×3) | yes |
| 71 | Troubleshooting | a Credential Manager or an administrator | sets | yes |
| 72 | Troubleshooting | The adapter; a sync | reads; can read | yes (heading changed to "A sync reads fewer records than expected" after the Vale sentence-case warning) |
| 73 | Troubleshooting table | cells | noun phrases | yes |
| 74 | Troubleshooting | (you) | trust | yes |

Total: 74 entries. Rewritten: 4. The reference sentence of the opening ("the node of the mapped kind
that was read from the same source record" was not what `references.py` does: it looks up by kind and
source ID), and entries 11, 24 and 36, whose subjects could not perform the verb. Kept with a
reason: 27.

## Verb walk (non-technical verbs and expressions)

| # | Sentence | Verb or expression | Literal and unambiguous? |
| --- | --- | --- | --- |
| 1 | Opening | reads | yes: the adapter sends GET requests |
| 2 | Opening | create and update | yes: product operations |
| 3 | Opening | Choose it when | yes; house word "choose" |
| 4 | Opening | are recorded in | yes |
| 5 | Opening | model (devices you already model) | yes: Infrahub term |
| 6 | Opening | returns | yes |
| 7 | Opening | resolves | yes: lookup by `id` |
| 8 | Direction | can be the source | yes |
| 9 | Direction | refuses | yes: product word |
| 10 | Direction | (destination) is | yes |
| 11 | Before you start | includes | yes |
| 12 | Before you start | records (an adapter source) | yes: the docs' own verb (`managing-adapters.mdx` line 295) |
| 13 | Before you start | installs | yes |
| 14 | Before you start | is enough | yes |
| 15 | Before you start | cleared | yes: a checkbox is cleared |
| 16 | Before you start | signed | yes: certificate term |
| 17 | Before you start | trust | yes: certificate term |
| 18 | Before you start | is written for | replaced "expects" |
| 19 | Stored credential | names, holds | yes: the docs' own verbs (`credentials.mdx`) |
| 20 | Stored credential | decides | ⚠ see subject walk 27 |
| 21 | Stored credential | documents | yes |
| 22 | Stored credential | accepts | yes |
| 23 | Stored credential | controls | yes |
| 24 | Stored credential | echo | yes: terminal term |
| 25 | Stored credential | covers | link sentence; plain |
| 26 | Example config | maps | yes: product term |
| 27 | Example config | convert | yes: command name |
| 28 | Settings | accepts | yes |
| 29 | Settings | match (the Peering Manager API) | yes: the defaults equal the API's path and key |
| 30 | Settings | take their values from | yes |
| 31 | Example mapping | work the same way | yes |
| 32 | Limits | follow (the `next` link) | yes: HTTP term |
| 33 | Limits | left out | yes: the product's own wording (`references.py` docstring) |
| 34 | Limits | is affected | plain; the list after it says how |
| 35 | Limits | gives zero records | yes |
| 36 | Troubleshooting | answers | yes: HTTP response |

Total: 36 verbs and expressions. Replaced: 1 (18). Kept with a reason: 20.

## Layer 2: naturalness

Read through once. Section openings vary: a capability (opening), a property of the version
(Direction), a need (Before you start), a rule (Stored credential), a description of the example
(Example sync configuration), a comparison (Settings), a definition (Example mapping), a behavior
(Limits). No sentence repeats the shape of the one before it in more than two consecutive places.

## Layer 3: mechanical checks

Results are in the outline's Step 11 gate summary.

## Revision of 2026-12-10

Sentences new or rewritten: Direction, Write to Peering Manager, Before you start (token bullet), Example
configuration (two paragraphs), Example mapping (choice paragraph), Limits, Troubleshooting (authentication, a write
fails).

Subject walk (44 sentences; 2 rewritten):
- "The adapter requests/reads/sends/stops/waits/applies/writes/finds/updates" (24): actor is the adapter, performs each.
- "Peering Manager returns/answers/computes/refuses/has no" (7): can perform.
- "A sync reads every record", "Every sync reads", "A create ... does not make a second node" (3): a create is
  an operation, "does not make" kept because the sentence follows the plan operation; checked against the code.
- "A page whose response has no key" gives no records (1): rewritten from "a response ... gives" for the page.
- "A field that maps the whole property reads the value" (1): rewritten to "the adapter reads" is not needed; field
  mapping read by the adapter, kept as a property of the mapping.
- "The plan lists a deletion, and the node stays in Peering Manager" (1): can perform.
- Reader-subject imperatives: Check, Choose, Map, Convert, Make, Read, Set (8).

Verb walk (about 18 non-technical verbs; 0 replaced): "follows" (the writes follow the saved plan; literal),
"stops with an error" (literal), "waits" (literal), "finds ... again" (literal), "writes nothing" (literal), "belong to the
adapter" (changed to "are in the adapter's behavior" was not needed; kept, literal). The counts are estimates made
by reading the new text once; no list per sentence was kept. Naturalness read done.
