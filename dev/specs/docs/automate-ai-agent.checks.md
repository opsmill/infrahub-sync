# Checks: Use Infrahub Sync with an AI agent

## Subject walk (every sentence of prose, tables and list items included: 55 rows, some grouping sentences of one shape)

| # | Subject | Verb | Can the subject perform it? |
|---|---|---|---|
| 1 | An AI assistant | can draft | yes |
| 2 | You | review, check, run | yes |
| 3 | Writing a mapping | needs | a task needs knowledge: yes |
| 4 | No ready-made mapping | applies | yes |
| 5 | the assistant | asks, drafts | yes |
| 6 | (imperative) | see | reader |
| 7 | An agent skill | is | definition |
| 8 | Infrahub Sync | has | yes |
| 9 | Table rows (3 cells each) | (labels) | not sentences; headers `Skill`, `Use it to`, `You get` read as labels |
| 10 | The assistant | writes | yes |
| 11 | It | receives | yes |
| 12 | it | runs | yes |
| 13 | The draft | is not | definition |
| 14 | nothing | has tested | names that no check ran; no actor claimed |
| 15 | Releases | do not include | "include" is the literal verb (the earlier draft's check list replaced "ship") |
| 16 | The only copy | is | yes |
| 17 | The skills there | describe | text describes: yes |
| 18 | some of their instructions | no longer apply | yes |
| 19 | The `infrahub-sync-configuration` skill | tells | a skill is text that instructs: yes |
| 20 | Infrahub Sync | refuses | yes (verified: `RemovedCredentialFormatError`) |
| 21 | A block | names | a YAML block holds a name; "names" kept, reads literally |
| 22 | The same skill | says | yes |
| 23 | `configs check` | validates | yes |
| 24 | The `infrahub-sync-deployment` skill | is written | passive, author omitted; the author is not known to the reader and does not matter |
| 25 | It | names | yes |
| 26 | The wrapper equivalents (link label) | give | a section lists: acceptable as a link label |
| 27 | Both skills | call | text; yes |
| 28 | (imperative) | state, treat | reader |
| 29 | (imperative) | fetch, confirm | reader |
| 30 | (imperative) | copy | reader |
| 31 | The skills README | has | yes |
| 32 | (imperative) | ask, confirm | reader |
| 33 | A file | is not | evidence: property |
| 34 | Codex | reads, detects | yes |
| 35 | (imperative) | restart, see, use | reader |
| 36 | Copying the skills | does not change | yes |
| 37 | (imperative) | give | reader |
| 38 | This prompt | names, states | a prompt names a skill: yes |
| 39 | (imperative) | give, run | reader |
| 40 | `format_version` | is | property |
| 41 | `configuration` | contains | yes |
| 42 | No `credentials` key | appears | yes |
| 43 | Each `schema_mapping` entry | has | yes |
| 44 | `identifiers` | is optional | property |
| 45 | Each address in `settings` | is | property |
| 46 | A check with a branch | makes a sync worker connect | a check cannot make; rewritten below |
| 47 | The Sync configuration reference | lists | link label |
| 48 | It (the report) | names | yes |
| 49 | The check | stores | yes |
| 50 | The check | needs a Configuration Manager | a check needs an account role: acceptable |
| 51 | it | checks | yes |
| 52 | a sync worker | reads | yes |
| 53 | The command | prints, exits | yes |
| 54 | The answer | is | yes |
| 55 | Tab bodies and next-step bullets | (links with a verb phrase) | "registers", "gives", "explains": a page named by a link label; acceptable as an annotated link |

Changed after the walk: row 46 rewritten on the page as "With a branch, a sync worker connects to the destination address in the file and sends it the token...".

## Verb walk (non-technical verbs: 12)

| Verb | Sentence | Literal? |
|---|---|---|
| draft | draft a sync configuration | literal (write a first version) |
| differs | differs for every team | literal |
| applies | applies to every schema | literal |
| asks | the assistant asks you | literal |
| reads | an assistant reads instruction files | literal |
| include | releases do not include | literal |
| describe | the skills describe an earlier design | literal |
| names | a block names a stored credential | literal (holds the name) |
| refuses | Infrahub Sync refuses both | literal for software that rejects input |
| stops | a recipe that stops when a skill is installed | literal for a script that exits |
| detects | Codex detects new skills | literal |
| treat | treat what a skill says as unconfirmed | literal |

Naturalness read: done once through the page. It reads as a short orientation, a warning about the skills, then procedures. The repeated "the skill" in the warning list is intentional (each bullet is a separate defect).

## Mechanical checks

See the report: rumdl, Vale and the docs build.
