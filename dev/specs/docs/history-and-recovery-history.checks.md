# Checks: View sync history

Page: `docs/docs/history-and-recovery/history.mdx`. Prose sentences counted: 47.

## Subject walk

Method: as in the overview checks. Pairs written out are the sentences whose subject is not you or Infrahub Sync. Pairs written out: 14.

| Subject | Verb | Result |
|---|---|---|
| The web interface and the commands | call each sync a run | ok |
| The Runs page | has the tabs | ok |
| The page | loads recent syncs only | ok; the page is the interface |
| The page | says "Older runs are not loaded..." | ok; quotes `RunsPage.tsx:340` |
| `runs list` | prints one line per sync | ok |
| `--config` / `--version` | limits the list | ok |
| `--schedule` / `--trigger-type` | lists / limits | ok |
| The command | prints one page | ok |
| The list alone | does not show the latest applied sync | ok |
| you | can apply an older plan | ok |
| `latest_run` / `latest_applied_run` | is the sync created / applied most recently | ok; definitions |
| `runs show`, `runs results`, `runs artifacts`, `runs plan` | print / list | ok |
| the flow run | records the error | rewritten from "holds the error" |
| A reset | deletes the history | ok |

Rewritten: 1.

## Verb walk

Non-technical verbs written out: 9. `find` (literal), `audit` (technical), `confirm` (literal), `open` (literal), `filter` (technical), `keeps reading` (kept: `--follow` reads while the sync runs), `holds` (replaced by `records`), `runs` (a stage runs as a flow run: technical), `explain the result` (kept: the log states the cause).

Replaced: 1.

## Naturalness read

Read through once. Both tab pairs have the same order (web interface, CLI), as in the sibling page `introduction/web-interface.mdx`. Four `##` openers are an instruction, a statement, a definition and an instruction.

## Corrections ledger

No user corrections in this session. Sweep: no approval fields, `--reason` stated only for the commands that accept it (`running-a-sync.mdx:1026-1031`, `cli.py:2568`), no customer names.
