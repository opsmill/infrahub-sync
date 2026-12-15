# Checks: View sync history

Page: `docs/docs/history-and-recovery/history.mdx`. Prose sentences listed: 142 (code blocks excluded; list fragments counted once each).

## Subject walk (all 142 sentences)

Method: for every sentence, subject and verb written out in groups below; "you" is the imperative reader.

| Section | Sentences | Subject and verb pairs | Result |
|---|---|---|---|
| Opening | 2 | (you) find; (you) read | ok |
| What the history holds | 8 | Infrahub Sync records / records / keeps; web interface and commands call; a sync has no branch; `runs list` shows; the page has no row; a sync shows `-` | ok |
| Find a sync, web | 12 | (you) open; tabs limit; Needs action lists; (you) filter; account sees; (you) search; row shows; page loads; search and tabs work; page says; (you) select; filters ask / apply | rewritten 2: "cover" replaced |
| Find a sync, CLI | 10 | `runs list` prints; sync adds; options `--config`, `--version`, `--schedule`, `--trigger-type` limit; command prints; it prints; `--limit` sets, `--all` reads; `configs list` takes | ok |
| Find a sync, Python and HTTP | 9 | `iter_runs` reads; `list_runs` reads; both accept; they take; (you) see; (you) send; parameters are; answer lists; (you) see | ok |
| Latest sync of each version | 9 | list does not show; (you) list; command prints; each has; `latest_run` is; `latest_applied_run` is; command prints; command says; client and API have; (you) see | ok |
| Record, web | 8 | (you) open; page has; sections are noun phrases; **Started by** reads | ok |
| Record, CLI | 11 | `runs show` prints / prints / prints / prints; `runs results` prints; `runs artifacts` lists; `runs plan` prints; `runs show` does not print; (you) read; line names; (you) see | ok |
| Record, Python and HTTP | 3 | methods return (one sentence); (you) send x2; (you) see | ok |
| Log and events | 19 | (you) read; event records; (you) need no access; (you) open; web interface shows; History shows; `runs logs` prints; `--stage` limits; `--follow` reads; `events` prints; `--run-id` limits; options limit; `read_run_logs` reads; (you) pass; (you) send; (you) see; Infrahub Sync records x2; event names; `GET /events` returns; command does not print | ok |
| Log retention | 3 | log stays; `runs logs` fails; (you) see | ok |
| Prefect | 7 | stage runs; record contains; (you) read; (you) filter; (you) filter; tags exist; `runs show` prints; line reads | rewritten 1: "The tags ... filter" replaced by "You can also filter" |
| Prefect subsection | 31 | line starts; Prefect lines have no prefix; (you) need no access; commands read; worker writes; flow run ends; worker writes; Prefect adds; next step is; it is; stage reports; worker publishes; key is; flow run adds; artifact contains; sync stops; log line reads; artifact is built (agent is the worker); artifact never contains; worker logs; outcome does not change; Infrahub Sync does not replay; worker refuses; flow run reads / logs / ends; line reads; flow run gets | ok |
| How long kept | 4 | Infrahub Sync does not delete; log stays; reset deletes; (you) see | ok |
| Next steps | 2 | link fragments | ok |

Rewritten: 3 (the two "cover" sentences and the tags sentence).

## Verb walk

Non-technical verbs and expressions written out: 13. `find`, `read`, `audit`, `check` (literal); `ask the Sync API` (technical); `cover` (twice, replaced by "work on" and "apply to"); `holds` (twice, replaced by "contains"); `stays available` (literal); `reads` for a log line `Started by ... reads` (literal); `exception` (literal); `replay` (technical term from the product's own message); `adds a version to the same key` (Prefect term).

Replaced: 4 (`cover` x2, `holds` x2).

## Naturalness read

Read through once. The four tab groups have the same order (web interface, CLI, Python client, HTTP API). The `##` openers are an instruction, a statement, an instruction, an instruction, a statement. The Prefect subsection keeps the older sentence rhythm because its text quotes log lines.

## Absence questions

Names the situation (audit, wrong data reported, scheduled syncs ran): yes. Every `##` and tab opener says what it is for: yes. Reader can decide something new: which interface shows which fact, where the account is, when the log is gone.

## Corrections ledger

No user corrections in this session. Sweep: no approval fields; `--reason` limited to commands that accept it (`cli.py:859, 893, 2295, 2340, 2395, 2465, 2668, 2709`); "run" only for the Runs page, `runs` commands, `run_id` and quoted log text; no customer names; example addresses use example.com.

## Facts checked against code (file:line)

See the outline section "What the research changed". Also: log text format `%s | %s` (`orchestration/flow.py:137`); last log line (`service/flow.py:2370-2375`); known-failure line (`flow.py:2523-2531`); artifact fields and next steps (`run_artifact.py:85-124`); refusal text (`flow.py:244-250`); tags (`service/orchestration.py:299-319`); `runs logs` options and polling (`cli.py:2990-3029`); `events` options (`cli.py:3071-3118`).
