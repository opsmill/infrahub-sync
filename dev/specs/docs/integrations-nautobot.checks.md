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
| 21 | Requirements | `localhost` | refers to | yes: definition (rewritten from "`localhost` in the worker's configuration is", which named the wrong place) |
| 22 | Requirements | a record missing either | fails (the run) | yes: the tutorial's statement of the requirement (rewritten from "in a measured run")  |
| 23 | Requirements | an administrator; an Adapter Manager or an administrator | records; installs | yes (rewritten: the imperative hid that only an administrator records a source) |
| 24 | Requirements | an administrator | records (with the button) | yes (rewritten from the button as subject) |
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
| 57 | Settings | the adapter; it | reads (with five requests); retries | yes (two sentences; the retry sentence now names the five HTTP statuses) |
| 58 | Settings | neither number | is | yes: definition |
| 59 | Settings | (reader, imperative) | see | yes |
| 60 | Example mapping | each entry | names | yes |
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
| 81 | Limits | the run | fails (with the message) | yes |
| 81a | Limits | a plan; applying the plan | records; does not delete | yes: the plan holds the deletions, and the apply step is the actor |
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

Count: 101 lines (100 numbered, plus #81a). Rewritten: 14 — #2 (from "so that a sync can create and
update", whose subject was the operation), #21, #22, #23, #24, #32, #45, #53, #56, #57, #63, #69,
#77, #79. Kept as weak but natural: 1 (#37). #53 was rewritten and is kept in its new form.

## Verb walk

Non-technical verbs and expressions, with the four questions from voice-and-tone: metaphor carrying
meaning, literal misreading, a more direct product term, natural after the fix.

| # | Verb or expression | Sentence | Result |
| --- | --- | --- | --- |
| 1 | reads | the adapter reads records | literal, kept |
| 2 | plans | Infrahub Sync plans the nodes | product verb (`plan`), kept |
| 3 | writes | writes them when you apply | literal, kept |
| 4 | names | a mapping names each endpoint | literal, kept |
| 5 | keep ... in use | keep Nautobot in use | literal, kept |
| 6 | keep Infrahub in sync | keep Infrahub in sync with it | product verb, kept (product-terminology) |
| 7 | has the source role | the adapter has the source role | "role" is the declaration's word, kept |
| 8 | refuses | registration refuses | product word in the code and docs, kept |
| 9 | includes | the image does not include | literal, kept |
| 10 | installs | an Adapter Manager installs | literal product operation, kept |
| 11 | refuses to connect | the client library refuses to connect | literal, kept |
| 12 | fails | the run fails | literal, kept |
| 13 | measured | the version measured | the platforms page's word, kept |
| 14 | fails the run | a record missing either fails the run | the tutorial's wording, kept (replaced "made the run fail in a measured run") |
| 15 | records (a source) | an administrator records the OpsMill repository | the `managing-adapters.mdx` word ("Record an adapter source"), kept |
| 16 | reports | registration reports | literal, kept |
| 17 | sends | the adapter sends the token | literal, kept |
| 18 | asks, display | the command asks for the token | literal, kept |
| 19 | refuses ... when it reads it | Infrahub Sync refuses the file | literal, kept |
| 20 | describes | the page describes | literal, kept |
| 21 | maps | the file maps endpoints | product verb, kept |
| 22 | load | load that schema | product operation, kept |
| 23 | reach | addresses the worker can reach | network sense, literal, kept |
| 24 | serves | an app serves `/api/plugins/bgp/` | literal HTTP sense, kept |
| 25 | look like | the blocks look like this | plain, kept |
| 26 | checks, skips | the adapter checks the certificate | literal, kept |
| 27 | trusts | the deployment trusts its certificate authorities | TLS term, kept |
| 28 | expands | Nautobot expands nested records | the Nautobot `depth` behavior, kept |
| 29 | adds | each level of `depth` adds nested records | literal, replaced "makes every response larger" |
| 30 | matters most | on large endpoints | plain, kept |
| 31 | set it no higher | set it no higher than your mapping needs | literal, kept |
| 32 | retries | the adapter retries a request | literal, kept; scope narrowed to five HTTP statuses |
| 33 | turning off the check | instead of turning off the check | literal, kept |
| 34 | links | links the device to the node | relationship sense, kept |
| 35 | records a placeholder | the adapter records a placeholder | literal, kept |
| 36 | refers to | a device refers to its location; `localhost` refers to | literal, kept |
| 37 | lists | Nautobot lists its endpoints | literal, kept |
| 38 | records as deletions | a plan records as deletions | literal, kept |
| 39 | answered | Nautobot answered a request | literal HTTP sense, kept |
| 40 | reach, answer in time | the worker cannot reach; Nautobot did not answer in time | literal, kept |
| 41 | shows | the worker log shows | literal, kept |
| 42 | save | `runs results` does not save | literal, kept |
| 43 | might expect | "names differ from what you might expect" | removed: hedge |
| 44 | carries | "includes its own copy of `pynautobot`" | avoided: the current page and the adapter changelog used "carries" in its non-literal sense |

Count: 44 lines. Replaced or removed: 3 (#14, #29, #43). One avoided while drafting (#44).
