# Checks: Sync history and recovery overview

Page: `docs/docs/history-and-recovery/overview.mdx`. Prose sentences counted: 40 (headings, code, comments and front matter excluded; a list item counts as one sentence).

## Subject walk

Method: for each sentence, the grammatical subject and its verb were written out and checked for whether the subject can perform the verb. Sentences: 40, all listed. Rewritten: 2.

| # | Subject | Verb | Result |
|---|---|---|---|
| 1 | Infrahub Sync | records | ok |
| 2 | You | read | ok |
| 3 | you | read | rewritten from "the record also tells you which recovery applies" (a record does not tell) |
| 4 | A long sync | can fail | ok |
| 5 | each command; the file | wrote; holds | ok (V2 CLI wrote `run.json`; the file contains four fields) |
| 6 | you | need | ok |
| 7 | Infrahub Sync; every sync | records; appears | ok |
| 8 | Infrahub Sync | records | ok |
| 9 | The web interface and the commands | call | ok; names a term, the one named in the vocabulary guideline |
| 10 | (you, imperative) | see | ok |
| 11 | Infrahub Sync | does not delete | ok |
| 12 | It (Infrahub Sync) | has no setting | ok |
| 13 | Prefect | keeps | ok |
| 14 | A fresh installation | deletes | ok; an operation with an effect, as `upgrade.mdx` states |
| 15 | Infrahub Sync; you | has no migration; move | rewritten from "a release that needs a new state needs a fresh installation" (a release is the subject of a verb it cannot perform) |
| 16 | The notes of each release; it | say; needs | ok; a document states, and the release needs a state, as in `upgrade.mdx` |
| 17 | (you, imperative) | see | ok |
| 18 | A different recovery | is possible | ok |
| 19 | The sync; it; Infrahub Sync | ends; failed; knows | ok |
| 20 | You | cannot resume | ok |
| 21 | You | remove | ok |
| 22 | The sync; Infrahub Sync; the worker | ends; cannot determine; stopped | ok |
| 23 | you | can resume | ok |
| 24 | nothing | is rolled back | ok |
| 25 | The changes | stay written | ok |
| 26 | (you, imperative) | see | ok |
| 27 | you | can verify, resume, cancel | ok |
| 28 | Replaying, reading, passing | are planned | ok |
| 29 | No date | is known | ok |
| 30 | Infrahub Sync | saves | ok |
| 31 | the worker; it | disappears; ends | ok |
| 32 | it (Infrahub Sync) | checks, resumes | ok |
| 33 | Automatic resume | is off | ok |
| 34 | (you, imperative) | see | ok |
| 35 | the cause | can be | ok |
| 36 | (you, imperative) | check, read | ok |
| 37 | (you, imperative) | find, read | ok |
| 38 | (you, imperative) | find, resume, replace, cancel | ok |
| 39 | (you, imperative) | see | ok |
| 40 | (you, imperative) | see | ok |

## Verb walk

Non-technical verbs and expressions written out: 14. Replaced: 2.

| Expression | Sentence | Result |
|---|---|---|
| find out | 2 | literal |
| fail, stop partway | 4 | literal; "partway" kept: the sync stops before the plan is complete |
| wrote | 5 | literal |
| appears | 7 | literal; a record is listed on the Runs page |
| call | 9 | names a term |
| keeps | 13 | literal, retains the records |
| deletes | 14 | literal |
| move to it | 15 | replaced "needs a fresh installation"; literal: you install a release afresh |
| identify | 18 | literal |
| stay written | 25 | kept: the changes remain in the destination |
| rolled back | 24 | technical term, and `plan/errors.py:598` uses it |
| disappears | 31 | kept: the worker stops sending heartbeats or Prefect reports the flow run as crashed; the vocabulary guideline uses "disappeared" |
| tells | 3 | replaced by "read its outcome to find" |
| resume | 23, 32 | product term |

## Naturalness read

Read through once, continuously. The sections open with a statement, a statement, a statement, an instruction-like condition, a statement and a condition. The second person is used where you read, choose or act, and the product is the subject where it acts alone. No sentence opens the same way twice in a row. One clause ("so when a release needs a new state, you move to it") was reworded after the read.

## Corrections ledger

No user corrections in this session. Sweep: no plan approval, no customer names or customer figures, no ticket numbers, no adapter environment variables, no figurative movement verbs, no benefit claims.
