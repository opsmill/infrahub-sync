# Checks: Review changes in a Proposed Change (proposed-change.mdx), second pass

Method: every prose sentence of the page, subject then verb, read by hand; code blocks, commands and table-free. Facts re-checked against `infrahub_sync/service/flow.py`, `branch_review.py`, `schedule_admission.py`, `schedules.py`, `failure_cause.py`, `cli.py`, `frontend/src/features/schedules/ScheduleSettings.tsx`.

## Subject walk (52 sentences, 0 rewritten)

Opening: A scheduled sync -> can write; The default branch -> does not change; your team -> merges; someone -> reviews; The review -> happens; Infrahub Sync -> has no approval step; a Proposed Change -> is (copular); you -> create/apply/open (tutorial); each run -> does.
Choose: A schedule -> writes; Schedule syncs -> describes (link text, a page that describes: acceptable); (imperative) open/select/choose; (imperative) Send; A schedule that only saves plans -> needs; Branch review -> has (limits); Only scheduled syncs -> can use; The destination -> must be; The Sync API -> refuses; The configuration version -> must not declare; The Sync API -> refuses; The left-out setting -> does not apply; A run -> writes; the Proposed Change -> states.
What each run does: A run -> does; (1) creates, (2) plans / deletes / ends, Infrahub -> holds, (3) writes, run -> writes, (4) opens, description -> names/gives, (5) closes/deletes; Your team -> has.
Find: The schedule page -> has/shows/does not link; (imperative) find; (imperative) select; (imperative) Review; Infrahub version control -> explains; The merge -> is; nobody -> reviews; A run -> cannot be verified; the Sync API -> refuses; The next scheduled run -> replaces.
Before the next run: a schedule -> reads; (imperative) Review; the schedule -> treats; the run -> closes; A value -> is deleted; (imperative) approve; the schedule -> starts, records; you -> merge; the next start -> runs; the start -> fails; the event -> records; A run -> leaves; The next successful run -> deletes; the branch -> keeps; (imperative) Open.
Token: The account -> needs; The token -> is; The default branch -> is named; the run -> fails; (imperative) Change; the run -> writes/records; These permissions -> come; requests -> were run; The deployment configuration -> lists.

Rewritten after the walk: none needed. One change made while writing: "Without them, the run writes the branch" now applies only to the permissions; the old text applied it to the `main` requirement too, which is wrong because the run fails before it creates a branch (`branch_review.py` `check_default_branch_is_main`, `flow.py` `_create_run_branch`).

## Verb walk (9 expressions)

- "writes ... to a branch": literal.
- "leaves out" (records): product term of the plan.
- "replaces": literal (close and delete).
- "is left unchanged": literal.
- "holds" (Infrahub holds no branch): literal.
- "treats each state differently": literal.
- "finds / Find": literal.
- "comes from the Infrahub source code": literal (source).
- "records a failure": literal.
None carried technical meaning figuratively; none replaced.

## Naturalness and absence questions

Read continuously. The page opens with the capability. The reader can decide whether their team uses branch review, how to switch, what to review, and what to do before the next run. The situation (a team reviews every change through a Proposed Change) comes from the plan entry; "when to choose it over the default branch" is not given by a source beyond the plan, so the page states what branch review does and not a recommendation.
