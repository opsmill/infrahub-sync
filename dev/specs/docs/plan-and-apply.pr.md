# Why

A reader who has registered a sync configuration could find the reviewed path (create, review, apply), the one-step `sync` and the Proposed Change review only inside the 1049-line "Run a sync" page. This change adds four pages to the "Plan and apply" section: an overview that explains what a plan is and compares the three ways to write it, and one page for each way. Plan approval is not described anywhere, as ADR 0071 removes it.

Pattern: a section overview and three how-to pages (the structure of the approved documentation plan, plan lines 1561-1789).

Out of scope (deferred):

- The old pages stay in place. `plan-and-apply/running-a-sync.mdx` still holds the full text; the new pages link into its sections ("Review the plan", "Recover from an interrupted apply", "Register the package", "Connect the CLI to the Sync API"). The page "Recover a failed sync" does not exist yet, so those links point at the old page.
- Sidebar entries, removal of copied sections, and redirects are done once at merge, because other pages are written in parallel.
- No screenshots.

## What changed

**Sidebar placement (needed at merge, not done here):** category "Plan and apply", in this order.

| Position | File | Type | Covers | Replaces or copies from | TODO comments |
| --- | --- | --- | --- | --- | --- |
| 1 | `plan-and-apply/overview.mdx` | Section overview | What a plan is, the three ways to write it, where a second person reviews | New; sources `running-a-sync.mdx` 157-183, 340-358, 962-995 | 3 |
| 2 | `plan-and-apply/create-review-apply.mdx` | How-to, tabs for CLI and web interface | Create, review, verify, apply and withdraw a plan | Copies and shortens `running-a-sync.mdx` 157-183, 255-431, 433-553. Replaces the plan entries "Preview and apply changes" and "Review and approve a plan". Remove or shorten the copied sections of `running-a-sync.mdx` at merge | 4 |
| 3 | `plan-and-apply/sync-without-review.mdx` | How-to, tabs for CLI, web interface and HTTP API | The one-step `sync`, its confirmation and its stop after the plan | Replaces `running-a-sync.mdx` "Run a sync without a review step" (962-995) | 3 |
| 4 | `plan-and-apply/proposed-change.mdx` | How-to | Branch review of a scheduled sync | Copies and shortens `automated-syncs/orchestration.mdx` 78-137. Keep that page; it holds the schedule reference | 4 |

`running-a-sync.mdx` stays as the fifth page until the other sections that it feeds exist; at merge its sidebar entry is replaced or kept, as the section owner decides. No old URL changes, so no redirect is needed for these four pages. If `running-a-sync` is removed later, its URL needs a redirect to `create-review-apply`.

What stayed the same: all factual content comes from the existing pages, the code, or the plan entries; no behavior is invented.

## How to review

### What needs reviewer attention

- `overview.mdx` "Why a team works from a plan": the version 2 versus version 3 contrast comes from the plan entry only (plan lines 1567, 1617).
- `overview.mdx` "Choose how to write the plan": the comparison table and the "when each fits" sentences. The "when" sentences are reasoning for the product owner to confirm.
- `sync-without-review.mdx` "Confirm the destination and the branch": quoted from `infrahub_sync/cli.py` 2128-2150 and 2205-2250 (exit codes 1 and 2).
- `proposed-change.mdx`: the run steps and the Proposed Change title copy `automated-syncs/orchestration.mdx` 87-119.

### Open questions for the reviewer or SME

Each is a `{/* TODO */}` comment in the page and a line on the Notion questions page.

- [ ] **Why-layer of the overview and the reviewed-plan page** (`overview.mdx`, `create-review-apply.mdx`): the situation paragraph comes from the plan entry; the capabilities page, roadmap and discovery brief were not re-read. Please confirm or correct.
- [ ] **When to choose each way** (`overview.mdx`, `sync-without-review.mdx`): only the NetBox demo tutorial states it. Please confirm.
- [ ] **Destination that is not Infrahub** (`overview.mdx`, `create-review-apply.mdx`, `sync-without-review.mdx`): what the pages say when the destination has no branches. Not known.
- [ ] **Branch default for `plan` and `apply`** (`create-review-apply.mdx`): only `sync` is documented to use `main` when no branch is given. Please confirm for `plan` and `apply`.
- [ ] **Problem types** (`create-review-apply.mdx`): name them on the page or link to the reference.
- [ ] **HTTP API request example** (`sync-without-review.mdx`): no request body was verified. Please supply or confirm it is out of scope.
- [ ] **Manual syncs through a Proposed Change (INFP-655)** (`proposed-change.mdx`): may the page state that they are planned?
- [ ] **Links into the Infrahub documentation** (`proposed-change.mdx`): the pages for reviewing, approving and merging a Proposed Change, and where to find it in the web interface.
- [ ] **Permissions** (`proposed-change.mdx`): whether an account limited to the listed permissions works. Tried only with an administrator on Infrahub 1.11.9 (`orchestration.mdx` 133-137).

## How to test

```bash
cd docs && pnpm install --frozen-lockfile && pnpm run build
uv run rumdl check docs/docs/plan-and-apply/*.mdx
vale docs/docs/plan-and-apply/overview.mdx docs/docs/plan-and-apply/create-review-apply.mdx docs/docs/plan-and-apply/sync-without-review.mdx docs/docs/plan-and-apply/proposed-change.mdx
```

Verification:

- Build: passed (`[SUCCESS] Generated static files in "build"`); every internal link resolves, as `onBrokenLinks` is set to throw.
- rumdl: no issues in the 4 files. Vale: 1 error on a comment (`infrahub` lowercase in a tutorial file name), fixed; 0 errors, 0 warnings, 0 suggestions on the re-run.
- Step 9 audit: factual (re-read against `cli.py`, `service.py`, the UI files, `running-a-sync.mdx`, `orchestration.mdx`), placement, customer data (none), voice failure modes, terminology, corrections ledger (no user corrections), overview page content, thin input (named in the TODO comments).
- Subject walks: 168 sentences listed, 3 rewritten. Verb walks: 29 expressions listed, 2 replaced. In `dev/specs/docs/plan-and-apply-*.checks.md`.
- Not verified: the HTTP API request body; the checkbox of the web confirmation was read; web interface pages were not opened in a browser.
- Rules read: every rule file in the Start, Research, Plan, Draft and Ship rows, and `step-6-build-verify.md`, `step-8-cross-reference.md`. Not read, with the reason: `step-5-sidebar.md` and `step-7-redirects.md` (this change edits no sidebar or redirect, by instruction), `step-11-lint-commit-push.md` (committing follows the group brief), `03-patterns/decision-rules.md` and the pattern files (structure fixed by the approved plan).

## Impact & rollout

- **Backward compatibility:** no URL changes. The four pages are new.

## Checklist

Left for the pull request template when the pull request is opened.
