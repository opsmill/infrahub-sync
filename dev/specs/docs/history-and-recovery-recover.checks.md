# Checks: Recover a failed sync

Page: `docs/docs/history-and-recovery/recover.mdx`. Prose sentences counted: 85.

## Subject walk

Method: as in the overview checks. Pairs written out are the sentences whose subject is not you or Infrahub Sync. Pairs written out: 26.

| Subject | Verb | Result |
|---|---|---|
| A sync that failed | has written | ok |
| Nothing | is rolled back | ok |
| A long sync | can stop | ok |
| The recovery you can use | depends on | ok |
| Infrahub Sync | can determine | rewritten from "knows" |
| The failure notice | shows | ok |
| the notice | has an Open run link | ok |
| `plan`, `verify`, `sync`, `apply` | print | ok |
| the `hint:` line | is shortened | ok |
| The error code and the message | come from Infrahub and vary | ok |
| ERROR line | names the error class | ok |
| `runs show` | prints | ok |
| The `resumable:` line | tells you | ok |
| The new plan | compares, holds | ok |
| A `sync` whose worker stopped while planning | wrote nothing | ok |
| `runs show` | prints one block | ok |
| `verify` | reads, reports, fails | ok |
| `matches` / `differs` / `missing` | means | ok; definitions |
| A result of `differs` | does not make `verify` fail | ok |
| A resume | applies, does not read, can repeat | ok |
| Repeating them | does not change the nodes | ok |
| The dialog | shows | ok |
| `--reason` | is optional | ok |
| A resume | writes to the branch the plan recorded | ok |
| Cancelling a sync | can leave changes with an unknown result | ok |
| A cancelled sync | cannot be resumed | ok |

Rewritten: 3 (including 2 "cannot tell" sentences, now "cannot determine").

## Verb walk

Non-technical verbs written out: 17. `finish` (literal), `stop` (literal), `fail` (literal), `rolled back` (technical), `stay written` (kept: changes remain in the destination), `identify` (literal), `remove the cause` (literal), `replace with a new plan` (literal), `take over` (kept: a person runs `verify` or `runs resume` in place of automatic resume; stated literally in the next clause), `disappeared` (kept: the source page uses it; the page names the two detections), `waits` (technical), `reaches` (data reaches a destination: kept, literal), `repeat` (literal), `overwrite`/`writes over` (literal), `cancel` (technical), `saves` (literal), `ends a write` (literal).

Replaced: 3 (`knows` to `can determine`; `tell` to `determine` twice).

## Naturalness read

Read through once. Numbered steps appear only in the CLI resume tab, where the order is a dependency (verify, read checksum, resume). The other sections are independent and have no numbers.

## Corrections ledger

No user corrections in this session. Sweep: no plan approval and no `approval-missing` reason; the interrupted case is identified by outcome and the `resumable:` line, not by phase names (see the TODO about phase names).
