# Checks: `docs/docs/integrations/aci.mdx`

Walks over every sentence of the rewritten page (all prose is new). Code blocks, YAML and MDX
comments are not walked. "Fixed" means the sentence was rewritten in the page.

## Subject walk (subject → verb → can it perform the verb?)

| # | Section | Subject | Verb | Result |
| --- | --- | --- | --- | --- |
| 1 | Opening | The Cisco ACI adapter | reads | Yes (software performs a read) |
| 2 | Opening | Each mapping entry | names | Yes (a file entry names a path) |
| 3 | Opening | each object | becomes | Yes (a record is created from it) |
| 4 | Opening | you | map | Yes |
| 5 | Opening | Any path | can be mapped | Yes (passive, reader acts) |
| 6 | Opening | the adapter | is not limited | Yes (property) |
| 7 | Opening | (you) | Choose | Yes (imperative) |
| 8 | Opening | The example sync configuration | maps | Yes (a file holds mapping entries) |
| 9 | Opening | The example | does not map | Yes |
| 10 | Opening | (you) | add | Yes |
| 11 | Sync direction | Version 1.0.1 of the adapter | declares | No: a version does not act. Fixed: "The declaration of adapter version 1.0.1 lists" |
| 12 | Sync direction | Registration | refuses | Yes (Sync's registration step, a product action) |
| 13 | Requirements | The Sync image | does not include | Yes (contents) |
| 14 | Requirements | An Adapter Manager or an administrator | installs | Yes |
| 15 | Requirements | registration | refuses | Yes |
| 16 | Requirements | a run | is refused | Yes (passive) |
| 17 | Requirements | The adapter | logs in, sends | Yes |
| 18 | Requirements | The worker | opens | Yes |
| 19 | Requirements | (you) | trust | Yes (imperative, inside a link) |
| 20 | Requirements | the certificates | apply | Yes (scope statement) |
| 21 | Requirements | The adapter | needs | Yes (property) |
| 22 | Requirements | an administrator; an Adapter Manager or an administrator | records; installs | Yes |
| 23 | Stored credential | The source block | names | Yes |
| 24 | Stored credential | A Credential Manager or an administrator | creates | Yes |
| 25 | Stored credential | The command | asks, does not echo | Yes (CLI prompts) |
| 26 | Stored credential | (you) | Do not write | Yes |
| 27 | Stored credential | registration | refuses | Yes |
| 28 | Stored credential | (you) | see | Yes |
| 29 | Example | (you) | Replace | Yes |
| 30 | Example | The full file | is | Yes (definition) |
| 31 | Settings | Registration | reports | Yes |
| 32 | Settings | The request time limit and the number of retries | have no setting | Yes (property) |
| 33 | Settings table | `url`, `api_endpoint`, `verify` cells | (noun phrases); "turn the check off", "keep it on" | Yes: values set by the reader change the check |
| 34 | Mapping | A mapping entry's `mapping` | is | Yes |
| 35 | Mapping | The adapter | sends, reads | Yes |
| 36 | Mapping | Each field's `mapping` | is | Yes |
| 37 | Mapping | This entry | creates | Borderline: the entry describes nodes that Sync creates. Kept, because the docs use "a mapping entry creates" for the same thing and the meaning is clear |
| 38 | Mapping | An `l1PhysIf` object | does not hold | Yes (contents) |
| 39 | Mapping | Its distinguished name | holds | Yes (contents) |
| 40 | Mapping | The adapter | provides | Yes |
| 41 | Mapping | the adapter | reads, records | Yes |
| 42 | Mapping | The filter | returns | Yes |
| 43 | Mapping | The adapter | resolves | Yes |
| 44 | Mapping | A mapping entry with no `fields` | reads nothing | Borderline: the adapter reads. Kept: short, and "reads nothing from the APIC" is unambiguous |
| 45 | Mapping | (you) | see | Yes |
| 46 | Limits | The adapter | sends | Yes |
| 47 | Limits | Every sync | reads | Yes (a sync is the product operation) |
| 48 | Limits | the adapter | does not read | Yes |
| 49 | Limits | Each request | has | Yes (property) |
| 50 | Limits | A GET request | is retried | Yes (passive) |
| 51 | Limits | The login request | is not retried | Yes |
| 52 | Limits | A `static` value | is not written | Yes (passive) |
| 53 | Limits | Objects of other classes | have no | Yes |
| 54 | Limits | two objects | are reported; the second is left out | Yes (passive) |
| 55 | Limits | the APIC | no longer returns | Yes |
| 56 | Limits | the plan | lists | Yes (the docs use "the plan lists") |
| 57 | Limits | apply | does not run | Yes (the command) |
| 58 | Troubleshooting | Problems | are listed | Yes |
| 59 | Troubleshooting | (you) | see | Yes |
| 60 | Troubleshooting | The messages | are written | Yes (passive) |
| 61 | Login refused | The worker log | has | Yes (contents) |
| 62 | Login refused | the plan | fails | Yes (a run stage fails) |
| 63 | Login refused | (you) | Check, set | Yes |
| 64 | Login refused | A login answer | must contain | Yes (requirement on contents) |
| 65 | Login refused | the login | fails | Yes |
| 66 | Login refused | The adapter | logs in | Yes |
| 67 | Unreachable | The plan | fails | Yes |
| 68 | Unreachable | the worker log | has | Yes |
| 69 | Unreachable | (you) | Check | Yes |
| 70 | Unreachable | A certificate that the worker does not trust | gives | No: a certificate does not give a message. Fixed: "When the worker does not trust the APIC certificate, the message is the same" |
| 71 | Unreachable | (you) | trust | Yes |
| 72 | Unreachable | `verify: false` | turns off | Yes (a setting changes behavior) |
| 73 | Interfaces | The plan | lists | Yes |
| 74 | Interfaces | the APIC; the transform | did not return; produced | Yes |
| 75 | Interfaces | `device` | is required | Yes (property in the schema) |
| 76 | Interfaces | the plan | leaves out; keeps | Yes (the docs use these verbs for the plan, running-a-sync.mdx lines 350-358) |
| 77 | Interfaces | (you) | Check | Yes |
| 78 | Interfaces | the `fabricNode` filter | keeps | Yes (a filter keeps records) |
| 79 | Interfaces | the worker log | has | Yes |
| 80 | Interfaces | You | do not need to set | Yes |
| 81 | Interfaces | Infrahub Sync | computes | Yes |
| 82 | Field empty | The attribute path | does not exist | Yes |
| 83 | Field empty | (you) | Compare | Yes |

Count: 83 sentences or clauses walked; 2 rewritten (11, 70); 2 kept as borderline (37, 44).

## Verb walk (non-technical verbs and expressions)

| # | Verb or expression | Sentence | Result |
| --- | --- | --- | --- |
| 1 | becomes | each object … becomes one record | Literal: one record per object. Kept |
| 2 | is not limited to | the adapter is not limited to the classes | Literal. Kept |
| 3 | records (the APIC records) | the APIC already records your fabric's switches | Literal: holds as data. Kept |
| 4 | entering … manually | without entering them manually | House word "manually". Kept |
| 5 | holds them | the APIC class that holds them | Literal: contains. Kept |
| 6 | lists | The declaration … lists the source role | Literal. Kept |
| 7 | opens the connection | The worker opens the connection | Network term. Kept |
| 8 | apply to | certificates … apply to the ACI adapter | Literal: are used for. Kept |
| 9 | records … once | an administrator records the repository as an adapter source | Product term ("Record an adapter source"). Kept |
| 10 | echo | does not echo it | Terminal term. Kept |
| 11 | reach | addresses that the sync worker can reach | Network term. Kept |
| 12 | added after | Path added after `url` | Literal. Kept |
| 13 | turn the check off / keep it on | `verify` cell | Literal. Kept |
| 14 | starting with | a path … starting with the class name | Literal. Kept |
| 15 | holds (dn holds node ID) | Its distinguished name holds the switch's node ID | Literal: contains. Kept |
| 16 | resolve | to resolve that ID | Technical term (name resolution). Kept |
| 17 | resolves … by | The adapter resolves the `device` reference by the source ID | Technical term. Kept |
| 18 | work the same | which work the same for every adapter | Literal. Kept |
| 19 | left out | the second is left out | Docs term (`left_out`). Kept |
| 20 | lists the delete | the plan lists the delete of its node | Docs wording. Kept |
| 21 | written to the worker log | messages … written to the worker log | Literal. Kept |
| 22 | must contain | A login answer … must contain | Literal. Kept |
| 23 | has passed | that number of seconds has passed | Literal. Kept |
| 24 | open a connection | the sync worker can open a connection | Network term. Kept |
| 25 | gives the same message | A certificate … gives the same message | Figurative "gives". Fixed with subject 70 |
| 26 | making the certificate trusted | without making the certificate trusted | Literal. Kept |
| 27 | keeps (filter keeps) | the `fabricNode` filter keeps the switch | Literal: does not remove. Kept |
| 28 | keeps the record without it | the plan keeps the record without it | Docs wording (`kept_without_relationship`). Kept |
| 29 | Compare | Compare the path with the object | Literal. Kept |

Count: 29 verbs or expressions listed; 1 replaced (25).

## Naturalness read

Read the page through once. Changes: none beyond the two fixes above. Sections open with a definition
(opening), a product rule (direction, requirements, credential), a direction to the reader
(example), a table (settings), a definition (mapping), a list (limits) and a pointer to where problems
are shown (troubleshooting), so no two adjacent sections open with the same construction.

## Absence questions

- The situation that makes the adapter relevant: the opening, marked with a TODO for the product owner.
- Every `##` opener says what the section is for: yes.
- What the reader can decide after reading: whether the adapter reads their APIC classes, what access to
  request, how to install it, and what the limits mean for a large fabric.

## Corrections ledger, checked against the page

1. Token refresh: the page states that a login answer must contain `refreshTimeoutSeconds` and that the
   adapter logs in again after that time. Holds.
2. `order`: the page says not to set it. Holds.
3. "Unable to locate the node device": not on the page; `peer_not_found_in_source` instead. Holds.
4. "Source only": the page states what the 1.0.1 declaration lists. Holds.
5. Vocabulary: "sync configuration" throughout; "configuration package" does not appear. Holds.
6. Classes read: the opening separates the adapter's reach from the example's classes. Holds.
7. Environment variables `CISCO_APIC_*`: not on the page (drafting decision 2026-12-09). Holds.

## Mechanical checks

Recorded in the outline's Step 9 gate summary and in the PR description.

## Revision pass (2026-12-10), new or changed sentences

Subject and verb of each new or changed sentence; all subjects can perform their verbs.

1. Front matter description: "Find which records ... and fix a sync" (imperative; reader). Verbs: find, configure, map, fix.
2. Table cells: "fabric nodes whose `fabricSt` is `active`", "physical interfaces whose ID contains `eth`" (definitions; the example's filters at `sync-configuration.yml` lines 106-109 and 128-131).
3. "The declaration of version 1.0.1 accepts Infrahub Sync from 3.0.0a1 up to, but not including, 4." Subject: a declaration; verb: accepts (property; `infrahub-sync-adapter.json` `sync_versions`).
4. "An install on another version is refused with `adapter-sync-version-unsupported`." Subject: an install; verb: is refused (passive, actor is Sync; `adapter_files/loading.py:1011`).
5. "set a new password with `credentials set apic-account --username <APIC username>`. The command replaces every field of the credential, so it needs the username again." Subject: the command; verb: replaces, needs (`credentials set --help`).
6. "On Docker Compose, print it with `docker compose logs ...`" (imperative; `deploy/observe/logs.mdx` lines 66-71).

Subject walk: 8 sentences listed, 0 rewritten. Verb walk: 9 verbs listed (find, configure, map, fix, accepts, refused, replaces, needs, print), 0 replaced.
Corrections ledger: all seven entries still hold.
