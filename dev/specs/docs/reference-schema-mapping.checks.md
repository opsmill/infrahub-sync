# Checks: Schema mapping reference

Second round. The walks cover every prose sentence of the page (tables, code, headings and the two TODO comments excluded): 121 sentences, numbered in page order. The first-round walk (38 sentences) is replaced.

## Subject walk (121 sentences listed, 12 rewritten)

| # | Subject | Verb | Result |
|---|---|---|---|
| 1 | The `schema_mapping` list | defines | a list declares; kept, same wording as round one |
| 2 | Each entry | maps | fine |
| 3 | This page | gives | a page gives a syntax: kept, the page opening is a reference lead |
| 4 | The linked pages | explain, give | link text names the page; fine |
| 5 | A validation with a branch | checks, reports | fine; a validation is an action of Infrahub Sync |
| 6 | (imperative) | See | fine |
| 7 | A minimal entry | (label) | fine |
| 8 | Infrahub Sync | creates or updates | fine |
| 9 | It (Infrahub Sync) | finds | fine |
| 10 | One entry | applies to | rewritten from "serves" |
| 11 | A source adapter | reads, applies, fills | fine |
| 12 | Infrahub Sync | uses | fine |
| 13 | The Infrahub adapter | reads, applies, does not use | rewritten: "it" was ambiguous |
| 14 | `name` | is | fine |
| 15 | `mapping` | is | fine |
| 16 | Its form | depends | fine |
| 17 | The page of each adapter | lists | fine |
| 18 | The adapters (seven named) | skip, read | fine |
| 19 | The Infrahub adapter | does not use | fine |
| 20 | The pages of two adapters | say | fine |
| 21 | Several entries | can map | fine |
| 22 | The sync configuration | maps | an example file maps a kind: fine |
| 23 | One entry, the other | has, keeps, refers | a filter keeps; an entry refers: fine |
| 24 | Each entry | loads | fine |
| 25 | The kind | uses | a kind uses identifiers: kept |
| 26 | Each item of `fields` | has | fine |
| 27 | An adapter | fills | fine |
| 28 | An adapter | ignores | rewritten from "is not read" |
| 29 | Some adapters | do not accept | fine |
| 30 | (imperative) | give | fine |
| 31 | `name`, `mapping` | is | fine |
| 32 | (imperative) | use | fine |
| 33 | The adapter | does not set | fine |
| 34 | Attributes | take | fine |
| 35 | (imperative) | Map | fine |
| 36 | `static` | sets | an option sets a value: kept |
| 37 | (imperative) | Use | fine |
| 38 | A `static` value | can be | fine |
| 39 | A field | has, uses | fine |
| 40 | A field | takes | fine |
| 41 | Adapters | differ | rewritten: round-two draft said an adapter "must test" |
| 42 | The adapters (five) and the example | set | fine |
| 43 | The adapters (five) | test, do not set | rewritten: "test whether the value is true" |
| 44 | A validation with a branch | checks | fine |
| 45 | A Dropdown attribute | needs | an attribute needs a value: kept |
| 46 | A relationship | needs | kept |
| 47 | `reference` | marks | an option marks a field: kept |
| 48 | The adapter | resolves | rewritten from "turns ... into" |
| 49 | The three adapters | match | fine |
| 50 | The two adapters | build | fine |
| 51 | The page of each adapter | describes | fine |
| 52 | Infrahub Sync | computes, writes | fine |
| 53 | A reference | is; Infrahub Sync can drop | fine |
| 54 | (imperative) | See | fine |
| 55 | `reference` | can name | fine |
| 56 | Infrahub Sync | looks up | fine |
| 57 | This | works | "this" is the lookup; fine |
| 58 | Planning | fails | planning is the stage of Infrahub Sync; kept, matches the term "plan" |
| 59 | Planning | fails | same |
| 60 | Infrahub Sync | records | fine |
| 61 | Infrahub | resolves | fine |
| 62 | Mapping both | can produce | fine |
| 63 | Infrahub Sync | refuses | fine |
| 64 | `identifiers` | lists | an option lists fields: kept |
| 65 | Infrahub Sync | uses | fine |
| 66 | Each identifier field | must be mapped | fine |
| 67 | The unique attributes | identify | fine |
| 68 | A kind | takes | kept |
| 69 | A composite identifier | lists | kept |
| 70 | Infrahub | identifies | fine |
| 71 | (imperative) | Choose | fine |
| 72 | Infrahub, NetBox, the mapping | identifies, has, derives | fine |
| 73 | The linked section | describes | fine |
| 74 | The plan | lists | fine |
| 75 | Apply | writes, does not apply | fine |
| 76 | (imperative) | See | fine |
| 77 | Infrahub | must be able to find | fine |
| 78 | The key | is | fine |
| 79, 80 | (list items) | | fragments of 78 |
| 81 | (imperative) | choose, list, map | fine |
| 82 | Every field of the key | must be | fine |
| 83 | A value | cannot be | fine |
| 84 | A component | starts with | rewritten from "belongs to" |
| 85 | Infrahub Sync | checks | fine |
| 86 | It | refuses | fine |
| 87 | The error | contains, names | fine |
| 88 | A validation with a branch | reports | fine |
| 89 | (imperative) | use | fine |
| 90 | The read-only `rule_id` | can stay | fine |
| 91 | (condition) | remove | fine |
| 92 | (imperative) | Use `filters` to exclude | rewritten from "`filters` excludes" |
| 93 | A filter | reads | fine |
| 94 | Each filter | has | fine |
| 95 | The filter | excludes | fine |
| 96 | A filter; the relationship | excludes; keeps | fine |
| 97 | The relationship; the plan | is; leaves out, lists | fine |
| 98 | The operations | convert | operations convert values: kept |
| 99 | A field or value | raises | a value cannot raise; rewritten below |
| 100 | A record | is kept | rewritten from the passive "are combined with AND" |
| 101 | (imperative) | Use `transforms` to calculate | rewritten from "`transforms` calculates" |
| 102 | Each transform | has | fine |
| 103 | Transforms | run; each one can use | rewritten from "sees" |
| 104 | The result; an expression | keeps; gives | fine |
| 105 | (imperative) | render | fine |
| 106 | An expression | leaves | fine |
| 107 | A key | makes ... fail | fine |
| 108 | Expressions | run | fine |
| 109 | An expression | can read, use, call | fine |
| 110 | The sandbox | refuses | fine |
| 111 | Infrahub Sync; the plan | leaves out; lists | fine |
| 112 | (imperative) | See | fine |
| 113 | Registration | checks | fine |
| 114 | A Jinja filter | fails | a filter fails when called; fine |
| 115 | An adapter | can register | fine |
| 116 | The ACI adapter; `aci_device_name` | registers; replaces, returns | fine |
| 117 | (imperative) | See | fine |
| 118 to 121 | linked pages | lists, explains, shows, list | link text names the page; fine |

Sentence 99 has the subject "A field or value ... raises an error". A value does not raise. Rewritten after this walk to "Infrahub Sync raises an error when the sync reads the source and a field or value cannot be converted". See the final text.

## Verb walk (30 non-technical verbs and expressions listed, 5 replaced)

| Expression | Sentence | Decision |
|---|---|---|
| defines | 1 | literal enough (a list states what each entry is); kept |
| maps | 2 | product term; kept |
| serves | 10 | figurative; replaced with "applies to both" |
| fills | 11 | literal for a value written into a field; kept |
| turns into | 48 | figurative; replaced with "resolves ... to" |
| belongs to | 84 | figurative; replaced with "starts with" |
| sees | 103 | figurative; replaced with "can use" |
| must test | 41 | cause not in a source; replaced with "differ in how they test" |
| skip | 18 | literal (the log says "skipping") |
| ignores | 28 | literal |
| loads | 24 | product term (the log says "Loading") |
| marks | 47 | literal |
| drop | 53 | product term on the configuration reference page |
| break a cycle | 53 | product term on the configuration reference page |
| resolves | 48, 61 | product term |
| records (a peer) | 60 | product term |
| leaves out | 97, 111 | house term in the vocabulary list |
| excludes | 92, 95 | house term for a filter in the vocabulary list |
| keeps | 96 | literal |
| renders | 104, 105 | Jinja term |
| gives (a number) | 104 | literal enough; kept |
| registers (a filter) | 115 | term used by the adapter code and the build page |
| refuses | 63, 86, 110 | product term |
| raises (an error) | 99 | Python term; subject fixed |
| looks up | 56 | literal |
| match | 49 | literal |
| build | 50 | literal |
| starts with | 84 | literal |
| apply | 75 | product term (apply a plan) |
| keeps (type) | 104 | literal enough; kept |

## Other checks run on this page

- Front matter `description`: one sentence.
- Vocabulary: "sync configuration", "mapping", "left out", "excludes", "deletion", "plan" used as in `dev/guidelines/documentation-vocabulary.md`.
- Corrections ledger: no user corrections in this session. The brief's four corrections were applied: `identifiers` optional; the custom adapter keeps falsy `static` values; no same-name VRF claim on the page; NetBox endpoints plural.
- Customer data pass: no customer, person or real address. Examples use `192.0.2.0/24`, NetBox demo names and neutral kinds.
