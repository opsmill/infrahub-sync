# Outline: Use Infrahub Sync with an AI agent

- Path: `docs/docs/automate/ai-agent.mdx`. Page type: how-to. Work type: rewrite of an existing page (reorganizing existing docs, one page).
- Plan entry: plan.txt lines 3576 to 3632. Target length 80 to 120 lines; the earlier round left 82.
- Branch: `docs/page-automate-ai-agent`, from `origin/docs/v3-sidebar-sections` (PR #476). Local only.

## Gate summaries (written here, the user is not available)

### Triage

Reorganizing existing docs: a rewrite of one page. The plan entry is the agreed structure; no outline from the user. Gaps: nothing says where the 3.0 skills live (open question already in the Notion questions page, "Where do the 3.0 agent skills ... live"); the page keeps its TODO. One PR, merged by the coordinator.

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

### Audit (Step 2)

Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus sidebar, no redirects mechanism (Step 7 skipped), base branch `docs/v3-sidebar-sections`, build `cd docs && pnpm run build`.

Findings from the earlier draft, each checked against the code:

1. The skills still exist only at revision `50a37242` (2 October 2026, a merge commit that is not on a release tag; reachable through the remote tag `backup/feature-v3-develop-2026-11-16`). `git show 744fa85d7` removed them from the tree on 1 October 2026 together with the Compose bundle. `.agents/skills` in this repository holds only spec-kit skills; no Infrahub Sync skill exists now. Releases carry no skills: the 3.0.0a6 pre-release has no assets and `pyproject.toml` line 154 packages only `infrahub_sync` and `opsmill_prefect_extras`.
2. The earlier page said the skill text names the wrapper and "configuration package". It missed the more harmful mismatch: the `infrahub-sync-configuration` skill tells the assistant to write a top-level `credentials` block with `provider: env` and `$credential` references. Infrahub Sync refuses both (`infrahub_sync/configuration/models.py` line 155, `RemovedCredentialFormatError`; "Write a sync configuration" says a top-level `credentials` key is refused). The same skill says validation works only for a registered version; `configs check` now validates a file (`infrahub_sync/cli.py` line 1202).
3. The clone and checkout recipe depended on the revision being reachable from a branch. A fetch of the revision by its hash works (tested against GitHub: `git fetch --depth 1 <url> <hash>`, then checkout), so the page uses that.
4. The check step was CLI only and said nothing about who may run it, what `--branch` does, or that a destination check sends the stored credential to the URL the file declares (`register-and-validate.mdx` lines 162 to 167; `credentials.mdx#who-can-use-a-stored-value`). That last fact matters for an AI draft: the reader must read every URL the assistant wrote before running a check with `--branch` or `--destination`.
5. `identifiers` is optional in code (`infrahub_sync/__init__.py` line 162, default `None`); the page said every entry lists it.
6. Codex discovery: `$REPO_ROOT/.agents/skills` is a documented project skill folder, and Codex detects new skills itself and needs a restart when one does not appear (checked on the Codex skills page, which the earlier link now redirects to `learn.chatgpt.com/docs/build-skills`).

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.5-spec-review.md`, `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

### Comparable docs and gaps (Step 2.7)

Lightweight pass, scoped to this page. Comparable: the Infrahub documentation page `overview/build-with-ai/setup.mdx` (named in the plan: what to install and why, then confirm the assistant found the skills). Taken from it: confirm discovery before any work. Adjacent mechanism a reader may confuse: the Infrahub Skills and MCP server for the Infrahub schema side; handled as a next-step link in the plan, not on this page (no source text for the link target; see questions).

Domain lifecycle (what a reader does with a draft after the page): check, register, validate, plan, apply. The page covers only check and hands the rest to "Register and validate a sync configuration" and "Run your first sync".

Gaps: (a) where the 3.0 skills live and who updates them (not sourceable; TODO and question kept); (b) when a reader should choose an assistant over writing by hand: Benoit's discovery call says "obviously more advanced users" and that documentation stays necessary (plan line 3582); the page states only the second point, as a pointer to "Write a sync configuration".

### Rules read, Step 3

`02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`

## Scope (Step 3)

- The change asked for: a rewrite to the plan entry (about 100 lines).
- Recommendation: the plan scope, plus the corrections found in the audit above, because the old text would send a reader with an assistant that writes a refused credential format. Left out: instructions for one assistant beyond installing the skills; the meaning of each validation finding ("Validation messages"); the first sync ("Run your first sync").
- Placement: Automate section, how-to, per the sidebar already in `docs/sidebars.ts` line 159. No cross-repo content.
- Pattern: single page. Steps are numbered where order is a dependency (install, check), and plain sections elsewhere.
- Interface tabs: used for the check of the draft file (same task in web interface, CLI, Python client, HTTP API).
- Pull request: one.

## Page shape

Opening (a capability): an AI assistant can draft a sync configuration from the source and the schema you describe; you review and check it and run every command.

1. The two skills (plan item 1). Source: skills README at revision `50a37242`, lines 1 to 17.
2. What the assistant does not do (item 2). Source: the README last paragraph and both SKILL.md files.
3. The skills predate 3.0 (item 3): where they are, what in them no longer applies (credential format, validation, wrapper, Compose bundle). Sources: SKILL.md files at the revision; `configuration/models.py` line 155; `cli.py` line 1202; `v2-to-v3.mdx#wrapper-equivalents`. TODO kept for where the 3.0 skills live.
4. Install the skills from that revision (reader actions 2). Sources: revision README "Install"; the Codex skills page.
5. What you give the assistant, and one prompt (item 4). Source: earlier page, shortened.
6. Check the draft (item 5), with tabs. Sources: `cli.py` 1202 to 1274; `client/client.py` 601; `service/config_routes.py` 1196; `register-and-validate.mdx`.
7. Next steps with annotated links.

## Facts checked against the code

- `configs check` validates a file that is not registered; `--branch` and `--destination` add the destination schema check; exit 1 on an error finding; exit 2 when the worker wait ends (`cli.py` 1202 to 1274).
- Check needs a Configuration Manager or an administrator (`service/config_routes.py` 1190 to 1192, `require_publisher`; `route_permissions.py` line 62).
- A sync configuration names a stored credential with `credential`; `credentials` and `$credential` are refused (`configuration/models.py` 155 to 160, 198).
- `check_configuration` on the Python client takes `ConfigurationCheckRequest(document=...)`, `branch`, `destination`, `wait_seconds` (`client/client.py` 601 to 621; exported from `infrahub_sync.client`).
- `POST /configs/validate` takes `document` or `configuration`; `branch` and `destination` query parameters; 202 with a job when either is set (`config_routes.py` 1196 to 1228).
- Web interface labels: "Register a configuration", "choose a file", "Validation branch" (`frontend/src/features/configurations/`).

## Changes needed elsewhere (also in the report)

- `docs/docs/reference/schema-mapping.mdx` line 31 says `identifiers` is required; the code makes it optional.
- `docs/docs/mapping/register-and-validate.mdx` line 93 keeps a TODO about who may run `configs check --branch`; the code (`require_publisher`) shows a Configuration Manager or an administrator.
- Open Notion question (Move from V2 to V3, remove "Wrapper equivalents"): this page links to `deploy/maintain/v2-to-v3.mdx#wrapper-equivalents`; keep that heading while this page links to it.
