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

## Revision round

Page: 369 lines. Prose sentences checked: about 230.

Subject walk, non-trivial subjects (24): the failure notice shows; the notice has a link; the failure record holds; the output has a line; a write times out; a request stops the apply; the guard is released; the counts are over positions; the uncertain changes are the ones that may have reached; the phase differs (rewritten to "the phase differs by who recorded the end"); a resume applies and repeats; the dialog shows; the page asks for and does not show; `verify` reads, reports, fails; matches/differs/missing mean; a result of `differs` does not make verify fail; a new plan reads; the check reads at most 2,000; the schedule counts; a plan or verify that you cancel ends cancelled; `reconciliation_required` is set; the hint line tells you; a worker records. Rewritten: 2.

Verb walk (19): holds, shows, stops, releases, repeats, keeps, leaves out, takes over, ends, waits, reads, checks, asks for, offers, reports, refuses, counts, continues, records. Replaced: 0 after reading each against its literal meaning.

Naturalness read: page read continuously; tab openers repeat on purpose, one per interface.
