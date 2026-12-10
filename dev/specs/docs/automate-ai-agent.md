# Outline: Use Infrahub Sync with an AI agent

- Path: `docs/docs/automate/ai-agent.mdx`. Page type: how-to. Work type: rewrite of an existing page (a smaller update in the workflow's terms, with a full rewrite agreed in the brief).
- Plan entry: plan.txt lines 3576 to 3632. Target length 80 to 120 lines; today 188.
- Gate summaries (written here, because the user is not available):
  - Triage: reorganizing existing docs, rewrite of one page. No outline from the user; the plan entry is the agreed structure.
  - Audit: the current page copies two skills from a revision of 2 October 2026 (commit `50a37242`, which exists in this repository), uses a 63-line shell recipe, a 55-line prompt, and says a draft cannot be checked before registration. The last statement is wrong: `configs check` validates a file that is not registered (`infrahub_sync/cli.py` line 1202). The page also sends the reader to "the NetBox tutorial" (`get-started/first-sync.mdx`, which is now "Run your first sync").
  - Scope: the plan entry's scope, no more.
  - Left out: instructions for one assistant beyond installing the skills; the validation findings (Validation messages); the first sync (Run your first sync).

## Page shape

Opening (a capability): an AI assistant can draft a sync configuration from the source and destination you describe, and can explain validation findings and deployment output; you review the draft and run every command.

1. What the two skills are (plan item 1). Source: `git show 50a37242:deploy/compose/skills/README.md` lines 1 to 17.
2. What the assistant does not do (item 2). Source: same README, last paragraph; the SKILL.md files at that revision.
3. Get skills that match 3.0 (item 3). No source says where 3.0 skills live. TODO in the page and a question in the questions file. The page states the known facts: releases do not ship them; the only copy is the revision above; its text names the removed `infrahub-sync-compose` wrapper and its states.
4. What you give the assistant (item 4). Source: the current page lines 97 to 149 (kept, shortened).
5. Check the draft (item 5). Sources: `infrahub_sync/cli.py` lines 1202 to 1260 (`configs check`); `docs/docs/mapping/register-and-validate.mdx` section "Check a file before registering it".
6. Next steps with annotated links.

## Facts checked against the code

- `configs check` validates a file that is not registered; `--branch` and `--destination` add checks against the destination schema (`infrahub_sync/cli.py` lines 1202 to 1240).
- A sync configuration holds the name of a stored credential, never a value (`dev/guidelines/documentation-vocabulary.md`).
