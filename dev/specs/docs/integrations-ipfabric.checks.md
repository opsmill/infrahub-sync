# Checks: IP Fabric adapter page

Page: `docs/docs/integrations/ipfabric.mdx`. Both walks cover every prose sentence and table cell of
the rewritten page; code blocks are excluded. "Fixed" marks a sentence rewritten during the walk.

## Subject walk (subject, verb, can it perform the verb)

| # | Sentence (start) | Subject | Verb | Result |
| --- | --- | --- | --- | --- |
| 1 | The IP Fabric adapter, `ipfabricsync`, reads the tables | the adapter | reads | yes |
| 2 | Each entry of a sync configuration's mapping names one table | the entry | names | yes (a key names a value) |
| 3 | the adapter reads every row of it | the adapter | reads | yes |
| 4 | With the example mapping, Infrahub Sync creates and updates Infrahub nodes | Infrahub Sync | creates, updates | yes. Fixed: was "a sync creates" |
| 5 | that IP Fabric discovered | IP Fabric | discovered | yes |
| 6 | Choose this adapter when IP Fabric discovery already records | reader; discovery | choose; records | yes |
| 7 | and you want Infrahub to hold those devices | you; Infrahub | want; hold | yes |
| 8 | Version 1.0.1 of the adapter is a source only | the version | is | yes (definition) |
| 9 | the adapter writes nothing to IP Fabric | the adapter | writes | yes. Fixed: was "It" for the version |
| 10 | Registering a sync configuration … is refused | registering (passive; Infrahub Sync refuses) | is refused | yes |
| 11 | Before the first sync, you need | you | need | yes |
| 12 | The adapter uses version 8 of the IP Fabric Python library | the adapter | uses | yes |
| 13 | which refuses a server of another major version | the library | refuses | yes |
| 14 | Infrahub Sync includes only the Infrahub adapter | Infrahub Sync | includes | yes |
| 15 | An Adapter Manager or an administrator installs `ipfabricsync` | the person | installs | yes |
| 16 | Infrahub Sync reports `missing-adapter` … and refuses a sync | Infrahub Sync | reports, refuses | yes. Fixed: was "registration reports" |
| 17 | The adapter's library needs `urllib3-future` | the library | needs | yes |
| 18 | the version on the public Python Package Index would replace the `urllib3` library | the package version | would replace | yes (installing it replaces the module) |
| 19 | The adapter's lock names a separate index for it | the lock file | names | yes. Fixed: was "takes it from" |
| 20 | Add … and restart them | reader | add, restart | yes |
| 21 | Without it, the install is refused | the install (passive) | is refused | yes |
| 22 | The adapter's libraries include compiled code | the libraries | include | yes |
| 23 | the worker's adapter directory must be on a mount | the directory | must be | yes |
| 24 | Otherwise a sync is refused | a sync (passive) | is refused | yes |
| 25 | Network access from each sync worker (list item, no verb) | — | — | not a sentence |
| 26 | To install the adapter, record … then install | reader | record, install | yes |
| 27 | For what an install checks … see | an install; reader | checks; see | yes. Fixed: was "Manage adapters describes" |
| 28 | The adapter authenticates with an IP Fabric API token | the adapter | authenticates | yes |
| 29 | Store it as a credential with one field | reader | store | yes |
| 30 | for each sync, the worker gets the value from the Sync API and gives it to the adapter | the worker | gets, gives | yes. Fixed at Step 9: was "passes it to IP Fabric", which named the wrong receiver |
| 31 | A Credential Manager or an administrator creates the credential | the person | creates | yes |
| 32 | the command asks for the token without showing it | the command | asks | yes (the CLI prompts) |
| 33 | The sync configuration names the credential and never holds the token | the file | names, holds | yes (contains) |
| 34 | A source block with the token in its `auth` setting is refused | the block (passive) | is refused | yes. Fixed: was "a block that writes" |
| 35 | To change or delete a credential, see | reader | see | yes. Fixed: was "the page covers" |
| 36 | The repository holds an example | the repository | holds | yes (contains) |
| 37 | Before you create a plan, load the example schema | reader | create, load | yes. Fixed: was "as the page describes" |
| 38 | Then register the sync configuration and run it | reader | register, run | yes |
| 39 | Table: "Address of the IP Fabric server …" | — | — | noun phrase |
| 40 | Table: "Whether the adapter checks the server's TLS certificate" | the adapter | checks | yes |
| 41 | Any other setting is refused | the setting (passive) | is refused | yes |
| 42 | Infrahub Sync stops a sync whose source block has no `base_url` | Infrahub Sync | stops | yes. Fixed: was "a sync … stops" |
| 43 | Setting `IPF_VERIFY` or `IPF_SNAPSHOT` … has no effect | setting a variable | has | yes. Fixed: was "the variables do not change" |
| 44 | the adapter always sets certificate checks … and always reads | the adapter | sets, reads | yes |
| 45 | Each mapping entry names an IP Fabric table path | the entry | names | yes |
| 46 | To find the path of a table, open … select … copy | reader | open, select, copy | yes |
| 47 | The table endpoints are listed in the IP Fabric API documentation | endpoints (passive) | are listed | yes. Fixed: was "the documentation lists" |
| 48 | The example mapping has one entry for each of these tables | the mapping | has | yes. Fixed: was "the example reads" |
| 49 | Table cells: table paths and kind names | — | — | identifiers |
| 50 | the adapter looks for the node … and relates the two nodes | the adapter | looks for, relates | yes. Fixed: was "a field links" |
| 51 | When it finds none … the plan contains no change | it (the adapter); the plan | finds; contains | yes. Fixed: was "the plan leaves" |
| 52 | a filter left the peer's row out | the filter | left out | yes (a filter excludes rows) |
| 53 | The rules that apply to every mapping are in the reference | the rules | are | yes |
| 54 | You cannot select another snapshot | you | select | yes. Fixed: was "no setting selects" |
| 55 | You cannot change it; the library's default is 5 seconds | you; default | change; is | yes. Fixed: was "no setting changes it" |
| 56 | The adapter does not set a field with `reference` … | the adapter | does not set | yes |
| 57 | The adapter uses it as the identifier of each row | the adapter | uses | yes |
| 58 | The adapter divides the value of any field named `speed` | the adapter | divides | yes |
| 59 | The adapter does not read rows with an empty `platform` … | the adapter | does not read | yes |
| 60 | Two rows … are reported as a `duplicate_source_identity` problem | rows (passive) | are reported | yes |
| 61 | A device that is in Infrahub … stays in Infrahub | the device | stays | yes (state) |
| 62 | The plan lists a delete for it | the plan | lists | yes (contains) |
| 63 | Infrahub Sync does not execute deletes when it applies a plan | Infrahub Sync | execute, applies | yes. Fixed: was "apply does not execute" |
| 64 | Troubleshooting: "The package index … is missing" | the index | is missing | yes |
| 65 | Troubleshooting: "The worker's adapter directory is on a mount" | the directory | is | yes |
| 66 | Troubleshooting: "The IP Fabric server is not version 8" | the server | is | yes |
| 67 | Troubleshooting: "The source block has no `base_url`, or names no credential" | the block | has, names | yes |
| 68 | Troubleshooting: "The peer's table is not mapped, a row was left out, or the column value does not match" | table; row; value | is not mapped; was left out; does not match | yes |

Count: 68 entries, 64 sentences or cells with a subject; 18 rewritten (17 during drafting, 1 at Step 9).

## Verb walk (non-technical verbs and expressions)

| # | Word, in context | Literal? | Result |
| --- | --- | --- | --- |
| 1 | "reads the tables" | yes | keep |
| 2 | "names one table" | yes, a key names a value | keep |
| 3 | "records what is deployed" | yes | keep |
| 4 | "hold those devices" | yes, "contain" | keep |
| 5 | "entering them manually" | yes; house word "manually" | keep |
| 6 | "writes nothing" | yes | keep |
| 7 | "refuses a server" | yes | keep |
| 8 | "includes only" | yes | keep |
| 9 | "would replace" | yes | keep |
| 10 | "takes it from a separate index" | figurative | replaced with "names a separate index" |
| 11 | "serves the same files" | yes, an index serves files | keep |
| 12 | "load compiled libraries" | yes | keep |
| 13 | "record the OpsMill repository as an adapter source" | yes, product term | keep |
| 14 | "gets the value … gives it to the adapter" | yes | keep (replaced "passes it to IP Fabric" at Step 9 for accuracy) |
| 15 | "asks for the token without showing it" | yes | keep |
| 16 | "never holds the token" | yes | keep |
| 17 | "covers changing and deleting" | about the page | removed |
| 18 | "holds an example" | yes | keep |
| 19 | "matches the example schema" | yes | keep |
| 20 | "stops a sync … with" | yes | keep |
| 21 | "has no effect" | yes | keep |
| 22 | "looks for the node" | yes | keep |
| 23 | "relates the two nodes" | yes, Infrahub term "relationship" | keep |
| 24 | "links the node to" | ambiguous with a hyperlink | replaced with "relates" |
| 25 | "left the peer's row out" | yes | keep |
| 26 | "leaves the existing relationship as it is" | figurative for "makes no change" | replaced with "contains no change" |
| 27 | "emptying it" | yes | keep |
| 28 | "divides" | yes | keep |
| 29 | "stays in Infrahub" | yes | keep |
| 30 | "lists a delete" | yes | keep |
| 31 | "execute deletes" | yes, product wording in "Run a sync" | keep |
| 32 | "open the table … copy the part of the address" | yes | keep |

Count: 32 verbs; 3 replaced (10, 24, 26) and 1 removed (17).

## Naturalness read

Read the page through once. Five list items in "Limits" start with "The adapter"; kept, because
each states a different behavior of the same actor and a reader scans them as a list. The
"Requirements" list uses bold labels, the same shape as "Limits".

## Absence questions

- The situation that makes the adapter relevant: stated in the second paragraph, labeled
  CLAUDE RECOMMENDED in an MDX comment.
- Every `##` opener says what the section is for: checked; "Direction", "Settings" and "Limits"
  open with a definition or a rule.
- What the reader can decide after reading: whether their IP Fabric version and their deployment
  can run the adapter, which credential to create, and which tables the example covers.

## Round 3 (full pass against `origin/main` of the adapter repository, 2026-12-10)

Changed or new sentences: 17. Subject and verb of each, with whether the subject can perform the verb:

1. "A reader" description front matter: imperative "Find, install, store, write" (reader). OK.
2. "The adapter ... reads the tables ... from the snapshot that the IP Fabric library names `$last`" - adapter reads. OK.
3. "An administrator records the repository ... as an adapter source, and an Adapter Manager or an administrator installs" - people act. OK.
4. "An administrator records ... then an Adapter Manager or an administrator installs the version" - OK.
5. "The tag ... follows the tag pattern" (TODO comment) - tag follows pattern. OK.
6. "The adapter always sets certificate checks ... and always reads the `$last` snapshot" - OK.
7. "The adapter stops a sync whose source block has no `base_url`" - adapter raises ValueError. OK.
8. "The device entry ... also uses `identifiers`" - an entry uses a key. OK, literal.
9. "open the table ... select ... copy" - reader. OK.
10. "IP Fabric describes this" - vendor documentation; "IP Fabric" as publisher. OK.
11. "The entries ... also use `filters` and `transforms`" - OK; "some fields use `static` values" OK.
12. "the plan contains no change" - plan contains. OK.
13. "No setting selects another snapshot" - OK.
14. "The adapter reads every row ... again on each sync, and does not read only the rows that changed" - OK.
15. "The IP Fabric library's default is 5 seconds" - OK.
16. "The adapter uses it as the identifier ..., and a table without it cannot be read" - table cannot be read: the adapter raises a KeyError; kept as a result statement. OK.
17. "Infrahub Sync does not execute deletes" - OK.

Verbs listed (non-technical): records, stops, names (`$last`), describes, copy, leaves out, reads. Replaced: 1 ("Infrahub Sync stops a sync" became "The adapter stops a sync", because the adapter raises the error). Count: 7 listed, 1 replaced.

Naturalness read once; the Limits list and Related pages list follow the sibling Slurp'it page.
