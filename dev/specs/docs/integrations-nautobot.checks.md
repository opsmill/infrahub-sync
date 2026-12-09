# Checks: the Nautobot adapter page

Page: `docs/docs/integrations/nautobot.mdx`. Walks made on the draft of 2026-12-09, after the
rewrites listed at the end of each walk. Code blocks are left out; table cells are included.

## Subject walk

One line per sentence or table cell: subject, verb, and whether the subject can perform the verb.

| # | Where | Subject | Verb | Can it? |
| --- | --- | --- | --- | --- |
| 1 | Opening | the `nautobot` adapter | reads | yes |
| 2 | Opening | Infrahub Sync | plans, writes | yes |
| 3 | Opening | you | apply | yes |
| 4 | Opening | a mapping | names | yes: the mapping holds the name |
| 5 | Opening | the adapter | reads | yes |
| 6 | Opening | (reader, imperative) | sync | yes |
| 7 | Opening | you | migrate, keep | yes |
| 8 | Direction | the adapter | has (the source role) | yes: property |
| 9 | Direction | it (the adapter) | reads, does not write | yes |
| 10 | Direction | registration | refuses | yes: a product step |
| 11 | Requirements | you | need | yes |
| 12 | Requirements | the Sync image | does not include | yes: property |
| 13 | Requirements | an Adapter Manager or an administrator | installs | yes |
| 14 | Requirements | the installed version | includes | yes: property |
| 15 | Requirements | the adapter | does not support | yes |
| 16 | Requirements | the Nautobot REST API | reports | yes |
| 17 | Requirements | the client library | refuses to connect | yes |
| 18 | Requirements | the run | fails | yes |
| 19 | Requirements | the version measured | is | yes: definition |
| 20 | Requirements | (list item) token whose user | can read | yes |
| 21 | Requirements | `localhost` | is | yes: definition |
| 22 | Requirements | a record without them | made (the run fail) | yes: cause observed in a run |
| 23 | Requirements | (reader, imperative) | record, install | yes |
| 24 | Requirements | "Add the OpsMill repository" (a button) | records | rewritten candidate: kept, because pressing it records the source (`managing-adapters.mdx` lines 69-71) and the sentence reads naturally |
| 25 | Requirements | registration | reports | yes |
| 26 | Requirements | a run | fails | yes |
| 27 | Stored credential | the source block | names | yes |
| 28 | Stored credential | the adapter | sends | yes |
| 29 | Stored credential | a Credential Manager or an administrator | creates | yes |
| 30 | Stored credential | the command | asks, does not display | yes |
| 31 | Stored credential | (reader, imperative) | do not write | yes |
| 32 | Stored credential | Infrahub Sync | refuses, reads | yes (rewritten from "the file is refused as it is read", which hid the actor) |
| 33 | Stored credential | validation | reports | yes |
| 34 | Stored credential | Store source credentials (a page) | describes | page as subject of "describes" in a link sentence; kept, the pattern is used across the site and names what is on the other side of the link |
| 35 | Example | the file | maps | yes: the file holds the mapping |
| 36 | Example | (reader, imperative) | load, replace | yes |
| 37 | Example | its `InfraAutonomousSystem` entry | reads | weak: kept, "an entry reads an endpoint" matches the mapping vocabulary of `write-a-configuration.mdx` |
| 38 | Example | the endpoint | exists | yes |
| 39 | Example | Nautobot | has, serves | yes |
| 40 | Example | (reader, imperative) | remove | yes |
| 41 | Example | the source and destination blocks | look like | yes |
| 42 | Example | (reader, imperative) | register, create, review, apply | yes |
| 43 | Settings table, `url` | (cell) the address | — | definition |
| 44 | Settings table, `url` | the adapter | sends | yes |
| 45 | Settings table, `verify_ssl` | the adapter | checks, skips | yes (rewritten from "Checks the certificate", whose subject was the setting) |
| 46 | Settings table, `verify_ssl` | the deployment | trusts | yes |
| 47 | Settings table, `depth` | (cell) an integer | sent | yes: passive, the adapter sends it |
| 48 | Settings table, `depth` | Nautobot | expands | yes |
| 49 | Settings | registration | refuses | yes |
| 50 | Settings | (reader, imperative) | set | yes |
| 51 | Settings | a mapping | reads | yes: mapping vocabulary |
| 52 | Settings | Nautobot 2.4.41 | returns | yes: the server returns |
| 53 | Settings | each level of `depth` | adds | weak: kept after rewrite from "makes every response larger"; Nautobot adds the records, and the sentence says so with "nested records" |
| 54 | Settings | (reader, imperative) | set | yes |
| 55 | Settings | registration | checks | yes |
| 56 | Settings | the run | fails | yes (rewritten from "a `depth` ... makes the run fail") |
| 57 | Settings | the adapter | sends, retries | yes |
| 58 | Settings | neither number | is | yes: definition |
| 59 | Settings | (reader, imperative) | see | yes |
| 60 | Map | each entry | names | yes |
| 61 | Map | fields | use | yes: property |
| 62 | Map | this mapping | reads | yes: mapping vocabulary |
| 63 | Map | the `model` field | maps, needs | yes (rewritten from "`device_type.model` reads a field") |
| 64 | Map | the `site` field | is | yes: definition |
| 65 | Map | the adapter | reads, links | yes |
| 66 | Map | Nautobot | does not return | yes |
| 67 | Map | the plan | reports | yes: the plan holds the problem |
| 68 | Map | the adapter | records, adds | yes |
| 69 | Map | (reader) you | write | yes (rewritten from "names differ from what you might expect", a hedge) |
| 70 | Map | Nautobot 2.x | has no | yes: property |
| 71 | Map | sites | are | yes |
| 72 | Map | a device | refers | yes: property of the record |
| 73 | Map | status fields | are | yes |
| 74 | Map | IP namespaces | are | yes |
| 75 | Map | Nautobot | lists | yes |
| 76 | Map | the schema mapping reference | describes | link sentence, as #34 |
| 77 | Limits | the adapter | reads, does not write | yes (rewritten from "Version 1.0.1 of the adapter is a source only") |
| 78 | Limits | it | does not read | yes |
| 79 | Limits | the worker | reads | yes (rewritten from "Each plan reads") |
| 80 | Limits | a list attribute | cannot have | yes: property |
| 81 | Limits | the run | fails | yes |
| 82 | Limits | the Generic REST API adapter | can read, reads | yes |
| 83 | Limits | the Nautobot adapter | reads | yes |
| 84 | Troubleshooting | `runs show` (a command) | reports | yes |
| 85 | Table, header | What you view / Cause / What to do | — | headers name the column's content |
| 86 | Table | no version | is | yes |
| 87 | Table | (reader) | ask | yes |
| 88 | Table | the sync configuration | names | yes |
| 89 | Table | Nautobot | answered | yes |
| 90 | Table | (reader) | check, set | yes |
| 91 | Table | the worker | does not trust | yes |
| 92 | Table | the worker / Nautobot | cannot reach / did not answer | yes |
| 93 | Table | the worker log | shows | yes |
| 94 | Table | a part of a path | is not | yes |
| 95 | Table | the server | runs | yes |
| 96 | Table | the adapter | does not support | yes |
| 97 | Table | `depth` | is not | yes |
| 98 | Troubleshooting | `runs results` | does not save | yes |
| 99 | Troubleshooting | (reader) | read | yes |
| 100 | Related pages | (each item) | — | descriptions are reader actions |

Count: 100 lines. Rewritten: 9 (#32, #45, #53, #56, #63, #69, #77, #79, and the opening #2, rewritten
from "so that a sync can create and update", whose subject was the operation). Kept as weak but
natural: 3 (#24, #37, #53).

## Verb walk

Non-technical verbs and expressions, with the four questions from voice-and-tone: metaphor carrying
meaning, literal misreading, a more direct product term, natural after the fix.

| # | Verb or expression | Sentence | Result |
| --- | --- | --- | --- |
| 1 | reads | adapter reads records | literal, kept |
| 2 | plans | Infrahub Sync plans the nodes | product verb (`plan`), kept |
| 3 | writes | writes them when you apply | literal, kept |
| 4 | names | a mapping names each endpoint | literal, kept |
| 5 | keep ... in use | keep Nautobot in use | literal, kept |
| 6 | keep Infrahub in sync | product verb, kept (product-terminology) |
| 7 | has the source role | role is the declaration's word, kept |
| 8 | refuses | registration refuses | product word in the code and docs, kept |
| 9 | includes | image does not include | literal, kept |
| 10 | installs | literal product operation, kept |
| 11 | refuses to connect | client library | literal, kept |
| 12 | fails | the run fails | literal, kept |
| 13 | measured | version measured | the platforms page's word, kept |
| 14 | made the run fail | a record without them | literal cause, kept |
| 15 | record (a source) | record the OpsMill repository | the `managing-adapters.mdx` word ("Record an adapter source"), kept |
| 16 | reports | registration reports | literal, kept |
| 17 | sends | adapter sends the token | literal, kept |
| 18 | asks, display | command asks for the token | literal, kept |
| 19 | refuses ... when it reads it | literal, kept |
| 20 | describes | page describes | literal, kept |
| 21 | maps | file maps endpoints | product verb, kept |
| 22 | load | load that schema | product operation, kept |
| 23 | reach | addresses the worker can reach | network sense, literal, kept |
| 24 | serves | app serves `/api/plugins/bgp/` | literal HTTP sense, kept |
| 25 | look like | blocks look like this | plain, kept |
| 26 | checks, skips | adapter checks the certificate | literal, kept |
| 27 | trusts | deployment trusts its certificate authorities | TLS term, kept |
| 28 | expands | Nautobot expands nested records | the Nautobot `depth` behavior, kept |
| 29 | adds | depth adds nested records | literal, replaced "makes every response larger" |
| 30 | matters most | on large endpoints | plain, kept |
| 31 | set it no higher | literal, kept |
| 32 | retries | literal, kept |
| 33 | turning off the check | literal, kept |
| 34 | links (the device to the node) | relationship sense, kept |
| 35 | records a placeholder | literal, kept |
| 36 | refers to | device refers to its location | literal, kept |
| 37 | lists | Nautobot lists its endpoints | literal, kept |
| 38 | answered | Nautobot answered a request | literal HTTP sense, kept |
| 39 | reach / answer in time | literal, kept |
| 40 | shows | worker log shows | literal, kept |
| 41 | save | `runs results` does not save | literal, kept |
| 42 | might expect | removed: hedge ("differ from what you might expect") |
| 43 | carries | removed earlier from the outline wording; the page uses "includes its own copy of `pynautobot`" |

Count: 43 lines. Replaced: 2 (#29, #42). One avoided while drafting (#43, "carries", which the
current page and the adapter changelog use in its non-literal sense).
