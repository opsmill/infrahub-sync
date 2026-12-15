# Outline: Incremental extraction (`docs/docs/reference/incremental-extraction.mdx`)

Gates are written here without a user pause, as the brief instructs.

## Gate 0: triage

- Kind of work: reorganizing existing docs, partly. The plan (plan.txt lines 385-395, 4081) says the page describes a feature the service does not use and moves to the contributor documentation, where `dev/knowledge/incremental-and-cache.md` already covers it. This pass does not move the file or change the sidebar. It states what a 3.0 reader gets, keeps the internal content, and marks it for the move.
- Missing: nothing a reader needs is missing. Not known: whether the page stays in Reference for readers after the move (plan line 275 says it stays in this pull request). Not asked again; it is in `reference.questions.md`.
- Route: Step 1, 2, 2.7, 3. No spec outline exists for this page.
- Pull requests: one commit on the local branch `docs/page-reference-incremental-extraction`; the coordinator merges.
- Repository: `opsmill/infrahub-sync`, docs in `docs/docs/`, Docusaurus, sidebar `docs/sidebars.ts` (not edited), base branch `docs/v3-sidebar-sections`, build `cd docs && pnpm run build`, lint `uv run rumdl check`, Vale installed.

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`

## Gate 2: audit of the existing page (52 lines)

| Section | Problem |
|---|---|
| Opening (lines 5-12) | Opens on the feature ("lets a run read only what changed") and puts the reader's fact (every run reads in full) after it. Says "Today, whether a run extracts incrementally ... is decided by the worker", which is wrong for 3.0: no worker setting exists, the engine call always passes `full_extract=True`. |
| The supported service | Correct core fact, but uses the terms "predecessor state" and "predecessor hydration" that no code or other page uses, and "later work" with no source. |
| Direct execution | Contributor content: cursors, side snapshots, schema sub-hash, `full_extract=False`. Claims check out (see checks). Belongs in `dev/knowledge/incremental-and-cache.md`. |
| What a saved plan records about deletes | Reader-relevant. Does not say that in 3.0 the value is always `true`, and that deletes are recorded and not executed. |
| Last paragraph | "Current timestamp-capable adapters include NetBox, Nautobot, and Infrahub" is correct against the declarations, but does not say that such an adapter still reads in full. |
| Headings | "The supported service" and "Direct execution" do not say what is below them. |

Inbound links (grep `incremental-extraction`): `introduction/how-it-works.mdx:39` and `release-notes/infrahub-sync/release-2_0_0.mdx:66`, both to the whole page. No link uses a heading anchor, so headings may be renamed. Sidebar entry: `docs/sidebars.ts:170`.

Rules read since the last gate: `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`

## Gate 2.7: comparable docs and facts from the code

- Feature class: a documented setting that is accepted and has no effect. Comparable practice (Airbyte full refresh against incremental sync modes, Meltano `state`) states first which mode applies to a reader. Not fetched in this pass; the page needs no borrowed structure, only the plain statement. Recorded as a limit of this pass.
- Lifecycle questions (domain-lifecycles has no row for Sync): plan, verify, apply, sync, convert from 2.x, register and validate. Each is covered in the outline below.
- Adjacent mechanism a reader could choose instead: none in 3.0. The 2.x options `--full-extract` and `--no-full-extract` no longer exist in the CLI (no match in `cli*.py`); the 2.0.0 release note still describes them and links here.
- Sourceable gaps: all content below. Not sourceable: when incremental reads will return to the service. Written as not known.

Rules read since the last gate: `02-workflow/step-2.7-content-audit.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`

## Gate 3: outline

Scope options:

- Smallest: add one paragraph at the top. About 6 lines. Leaves the wrong first paragraph and the undefined terms.
- Chosen (the brief's scope): rewrite the top for the 3.0 reader, add the setting, migration and deletes sections for readers, keep the internal content under one heading with a TODO. About 70 lines. Reason: the reader's facts and the move-to-contributors content must not share a paragraph.

Placement: stays at `reference/incremental-extraction.mdx` in this pass (navigation map: Reference holds look-up material; the plan moves the internal part later). Pattern: single page. Page kind: concept and reference, so a noun-phrase title.

Sections:

1. Opening. A plan and a sync read every record of the source and the destination; the `incremental` setting is accepted and not used. Source: `execution.py:1223` (default `full_extract=True`), `service/flow.py` (no caller passes `False`), `potenda/__init__.py:739-753`; the setting is `IncrementalConfig` at `infrahub_sync/__init__.py:182`, accepted at `configuration/models.py:217`.
2. What a plan and a sync read. Each stage starts in an empty private directory (`service/scratch.py:41-52`); `verify` and `apply` do not extract (`execution.py:1290-1304`); `runs show` prints `mode=full` for each side (`potenda/__init__.py:922`, `create-review-apply.mdx`).
3. The `incremental` setting. `full_resync_every` default 10, read by no code (grep). Warning `optional-feature-unqualified` (`configuration/warnings.py:136-160`, severity warning does not prevent a sync, `validation-messages.mdx:15`). Which adapters declare support: bundled Infrahub (`adapters/infrahub.adapter.json:29`), NetBox and Nautobot (adapters repository `origin/main`); the other nine declare false. Even with support, the read is full.
4. Moving from 2.x. `configs convert` keeps `incremental` only for a source that declares support and lists a dropped key with its reason (`conversion.py:476-483`, `cli.py:1359`). The 2.x options `--full-extract` and `--no-full-extract` do not exist in 3.0.
5. Deletes in a plan. Deletes derived only when both sides are read in full (`potenda/__init__.py:1159`, `plan/derive.py:929`); every 3.0 read is full, so `delete_operations_computed` is `true`; `plan` prints a notice only when it is `false` (`cli.py:1721`); recorded deletes are not executed by `apply` (`cli.py:1724-1727`).
6. How incremental reads work in the engine (contributors). TODO to move to `dev/knowledge/incremental-and-cache.md`. Direct execution cache layout, `force_full_extract`, `should_use_incremental` conditions, cursor needs `safe`, `cursors.json` never written (`persist_cursors_for_run` has no caller), per-resource fallback (`potenda/__init__.py:779-794`), `runs_since_full_extract` in the product store always 0 (`service/flow.py:530-546`, `product_store/store.py:3367`).

What the research changed: the old "predecessor state" and "predecessor hydration" terms are dropped because no code or other page defines them. The old claim that the worker decides the mode is replaced by the code fact that nothing selects it.

Left out of the chosen scope: the move itself, the sidebar entry, and the 2.0.0 release note text (another page).

Rules read since the last gate: `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`

## Gate 9 and 10 (no pause)

Audit passes and the pull request body are in `reference-incremental-extraction.checks.md` and the report. Rules read since the last gate: `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`. Not read: `02-workflow/step-5-sidebar.md`, `02-workflow/step-7-redirects.md` (the sidebar and URL do not change), `03-patterns/overview-page-content.md` (the page does not introduce a capability), `02-workflow/step-2.5-spec-review.md` (no outline was given).
