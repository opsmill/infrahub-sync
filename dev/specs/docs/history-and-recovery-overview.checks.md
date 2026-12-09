# Checks: Sync history and recovery overview

Page: `docs/docs/history-and-recovery/overview.mdx`. Prose sentences counted: 38 (code, comments and front matter excluded).

## Subject walk

Method: the subject and verb of each sentence were read for who performs the verb. The pairs below are the sentences whose subject is not you or Infrahub Sync, which are the ones that can fail. The other sentences have you, Infrahub Sync or a definition as subject and were read, not written out. Pairs written out: 17.

| Subject | Verb | Result |
|---|---|---|
| A long sync | can fail | ok |
| the result of a sync | was printed, not saved | ok (V2 CLI printed it) |
| a failed sync | left little to inspect | ok; kept: describes V2 |
| Teams | need to know | ok; a role, not the reader |
| The web interface and the commands | call each sync a run | ok; names a term |
| A reset | deletes | ok; a command with an effect |
| the documented upgrade | is a reset | ok |
| an upgrade | deletes the history | rewritten from "the history does not survive an upgrade" |
| A different recovery | is possible | rewritten from "Each case allows a different recovery" (a case cannot allow) |
| nothing | is rolled back | ok |
| The changes written before the failure | stay written | ok |
| Replaying, reading, passing | are planned | ok |
| Automatic resume | is off by default | ok |
| the cause | can be the service | ok |
| Infrahub Sync | cannot determine whether a change was written | rewritten from "cannot tell"; the product determines, it does not know |

Rewritten: 3.

## Verb walk

Non-technical verbs written out: 12. `finish` (a sync from where it stopped, literal), `fail` (literal), `stop` (literal), `keep` (retain, literal), `deletes` (literal), `survive` (replaced by `deletes`), `allows` (replaced by `is possible`), `tell` (replaced by `determine`), `check` (literal), `read` (literal), `stay written` (kept: the changes remain in the destination), `left little to inspect` (kept: states that V2 saved little).

Replaced: 3.

## Naturalness read

Read through once. The three section openers differ in shape (statement, list, instruction). No sentence opens the same way twice in a row.

## Corrections ledger

No user corrections in this session. Sweep: no plan approval, no customer names, no adapter environment variables.
