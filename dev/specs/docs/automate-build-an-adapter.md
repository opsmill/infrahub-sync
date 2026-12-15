# Outline: Build an adapter

- Path: `docs/docs/automate/build-an-adapter.mdx`. Page type: how-to with reference tables, for an author of an adapter. Work type: rewrite of an existing page (reorganizing existing docs, one page). Today 493 lines.
- Plan entry: plan.txt line 3634 ("Build an adapter [planned, a page for development use exists]"). The entry is older than the code: it says a registered sync can use only adapters that ship with Sync, and that the Python instructions move to contributor documentation. Since pull request #463 (merged 2026-12-09) an adapter installs from Git, so the entry's scope is replaced by the page as it stands plus the fixes below. Not decided in any source: a conformance test suite (plan "Test a custom adapter with the conformance suite", status planned).
- No outline came from the user; the plan entry and the existing page are the agreed structure.

## Gate summaries (written here, because the user is not available)

- Triage: reorganizing existing docs (one page), full workflow. Missing input: when to build an adapter (the plan says it "stays planned"). The page states it from `dev/guides/adding-an-adapter.md` ("Before writing one, check whether you can avoid it") and `integrations/overview.mdx` (three conditions), both sourced.
- Audit (existing page, read in full): opens with "This page is for ..." and "describes ..." (layout-referential); no situation for building an adapter; the source-creation example omits the token prompt and `--public`; the real install example omits `--yes`; says Peering Manager depends on `genericrestapi` (it depends on `djangorestapi`, which depends on `genericrestapi`); the paragraph on `config.destination.settings` is hard to follow; no word on credentials in adapter code; the refusal list omits `adapter-sync-version-unsupported`, `adapter-module-collision`, `adapter-library-missing`; the test section covers only a deployment run; nothing says whether the plugin loader and `INFRAHUB_SYNC_ADAPTER_PATHS` apply.
- Plugin loader and `INFRAHUB_SYNC_ADAPTER_PATHS`: they do not apply to a registered sync. `infrahub_sync/plugin_loader.py` is reached only from `utils.import_adapter`, which runs for a run that has no runtime model plan (`utils.py` 114-146); the direct Prefect flow that started such runs is retired, so only a test or a development script builds one (`utils.py` `_adapter_classes` docstring). A registered run takes the source classes from the installed adapter version (`runtime_schema/worker.py` 100-180, 249-280) and `resolve_installed_adapter_class` "no run calls it" (`plugin_loader.py` 706-717). Registration refuses `source.adapter` (`configuration/models.py` 242, 284). The behaviour is documented on `deploy/install/adapters.mdx` section "Load an adapter from a file path, for development only", so it is not undocumented; this page gets a short section that says it does not apply and links there.
- Comparable docs (Step 2.7): Airbyte, Meltano and Nautobot SSoT were the plan's benchmarks for the section; their custom-connector pages list prerequisites, project layout, a test step and the install step, which this page already has. Gap found: when to choose building over configuring (added, sourced) and a test step that is not a deployment run (added, sourced from `dev/guides/testing-an-adapter.md`).
- Scope: the fixes above plus the new "When to build an adapter" and "Code that a registered sync does not load" sections. Left out and why: a conformance suite (no source, TODO); install and removal procedures (they belong to "Install and manage adapters"); per-adapter pages (Integrations section).
- Pull requests: none from this agent (the coordinator merges).

## Page shape

1. Opening (capability and situation): an adapter is a Python project that reads one source system; you build one when the system has no adapter and its API fails a Generic REST API condition; you install it from Git. Source: `dev/guides/adding-an-adapter.md` 15-22, 58-70; `integrations/overview.mdx` 10-16, 48.
2. When to build an adapter (new). Sources as above.
3. How an adapter reaches a deployment (kept, rewritten): install request reads Git as data (`service/adapter_source_install.py` 1-18), worker installs wheels with `uv` (`adapter_files/worker_download.py` 9-16), no code runs at install.
4. What you need (kept; adds the token for the repository).
5. The layout of a project, `pyproject.toml`, the declaration, the adapter classes (kept; credentials and the source call clarified).
6. A destination adapter (kept; names `read_planned_nodes`).
7. Libraries that Sync provides, and the lock (kept; pre-release rule restated from `libraries.py` `check_sync_versions`).
8. Install the adapter (corrected commands).
9. Extend an adapter that OpsMill maintains (Peering Manager chain corrected).
10. What an install refuses (adds three codes).
11. Test an adapter (project tests, then a development deployment).
12. Code that a registered sync does not load (new, answers the plugin loader question).
13. Write an adapter class, Add Jinja filters (kept; examples checked against `infrahub_sync/__init__.py`).
14. Related pages (annotated).

Rules read since the skill started: `01-principles/gate-discipline.md`, `02-workflow/step-0-triage.md`, `02-workflow/step-0.5-detect-repo.md`, `02-workflow/step-1-preflight.md`, `02-workflow/step-2-audit.md`, `02-workflow/step-2.7-content-audit.md`, `02-workflow/step-2.5-spec-review.md`, `04-infrahub/domain-lifecycles.md`, `01-principles/no-customer-pii.md`, `01-principles/corrections-ledger.md`, `02-workflow/step-3-outline.md`, `04-infrahub/docs-navigation-map.md`, `01-principles/product-terminology.md`, `03-patterns/overview-page-content.md`, `02-workflow/step-4-create-files.md`, `01-principles/voice-and-tone.md`, `01-principles/actors-and-causality.md`, `01-principles/right-altitude.md`, `01-principles/explain-and-describe.md`, `01-principles/steps-vs-sections.md`, `01-principles/failure-modes.md`, `01-principles/checking-prose.md`, `02-workflow/step-6-build-verify.md`, `02-workflow/step-8-cross-reference.md`, `01-principles/audit-rigor.md`, `01-principles/spec-drift.md`, `02-workflow/step-9-pre-pr-audit.md`, `02-workflow/step-10-pr-description.md`, `02-workflow/step-11-lint-commit-push.md`, `_checklist.md`.
Not read, with reason: `03-patterns/decision-rules.md`, `single-page-merge.md`, `hub-and-spokes.md`, `hub-and-spoke-scope.md`, `tutorial-extraction.md`, `01-principles/tutorial-shape-test.md` (one existing page, not a new feature, no tutorial), `03-patterns/comparison-page.md` (not a comparison page), `02-workflow/step-5-sidebar.md` and `step-7-redirects.md` (no sidebar or URL change; Steps 5 and 7 skipped by name).
