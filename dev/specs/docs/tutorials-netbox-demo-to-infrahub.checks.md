# Checks: Sync the public NetBox demo into Infrahub (round 2)

Prose written or rewritten in this round: the section "When a run fails", the deletion paragraph of step 9, the front matter description, and the TODO comments. Unchanged prose from round 1 was read again for naturalness only; its walks are in the round 1 file that this file replaces.

## Subject walk (13 sentences)

| # | Subject | Verb | Can the subject do it? |
|---|---|---|---|
| 1 | `plan`, `apply`, `sync` (commands) | print | yes |
| 2 | the Sync API | recorded | yes |
| 3 | they (the commands) | print | yes |
| 4 | you (imperative "see") | see | yes |
| 5 | that output | does not explain | rewritten: kept, a printed output can fail to explain; the reader is the subject of "read" |
| 6 | you (imperative "print") | print | yes |
| 7 | it (the record) | repeats, includes | yes, the record holds those lines |
| 8 | the `ERROR` line | names | yes |
| 9 | it (the address) | is | yes |
| 10 | the state message | contains | yes |
| 11 | the development stack | publishes | yes, Compose publishes the port |
| 12 | the plan | lists | yes |
| 13 | an apply | records, never runs | yes |

Two sentences changed in this walk: "Recover a failed sync lists the causes" (a page as subject) became "For the causes ..., see Recover a failed sync"; "Troubleshooting lists the errors" became "For the errors ..., see Troubleshooting".

## Verb walk (10 verbs)

print, repeat, include, name, contain, publish, list, record, run, see. Each has its literal meaning. One expression was replaced: "go one level down" (figurative) became "read the record and the log of the run, then the flow run".

## Naturalness read

Read the whole page continuously. The step sections open differently on purpose (a purpose sentence, a definition, a choice, a procedure). No change made.

## Mechanical checks

See the report of the work: rumdl, Vale, docs build.
