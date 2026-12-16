# Releasing Infrahub Sync

Maintainer-only runbook for publishing new releases of `infrahub-sync` to [PyPI](https://pypi.org/project/infrahub-sync/).

## Overview

The project uses an automated release system powered by GitHub Actions. There are three ways to publish a release:

1. **Automated release** (recommended for regular releases)
2. **Manual GitHub release** (for controlled releases)
3. **Manual workflow dispatch** (for emergency or custom releases)

## Prerequisites

Before publishing, ensure:

- You have write access to the repository
- The `PYPI_TOKEN` secret is configured in repository settings
- The `GH_INFRAHUB_BOT_TOKEN` secret is configured (for automated releases)

## Method 1: Automated release (recommended)

This is the standard release flow. Nothing about a release is edited by hand: dispatching `trigger-push-stable.yml` prepares a release pull request, and merging that pull request publishes the release.

Preparation is dispatched, not triggered by a merge. It used to fire on every push to `main`, which re-opened or force-updated the release pull request under whoever was reviewing it — deciding to release is a separate act from merging.

### Step 1: Label your pull requests

Apply appropriate labels to PRs before merging. Labels determine the version bump:

| Label | Version Bump | Use When |
|-------|--------------|----------|
| `changes/major` | Major (1.0.0 → 2.0.0) | Breaking API changes |
| `changes/minor` | Minor (1.0.0 → 1.1.0) | New features, refactoring |
| `changes/patch` | Patch (1.0.0 → 1.0.1) | Bug fixes, docs, maintenance |

The bump labels live in `.github/version-drafter.yml`. Every normal pull request must have exactly one — `release-label-check.yml` fails the pull request otherwise; `type/*` labels classify work but do not affect the release version. Dependabot and `update-infrahub-sdk.yml` apply `changes/patch` themselves. Apply the release-intent label manually:

| PR Title Pattern | Recommended Label |
|------------------|-------------------|
| Contains `breaking` or an incompatible API change | `changes/major` |
| Contains `enhance`, `improve`, `feature`, or `refactor` | `changes/minor` |
| Contains `fix`, `docs`, `chore`, or a dependency update | `changes/patch` |

Every pull request into `main` must also carry a news fragment under `changelog/`, but no CI check enforces this at present. The `pull_request` trigger of `changelog-check.yml` is commented out while the towncrier rollout is reconsidered, so reviewers check for the fragment. Dispatching the workflow manually does not check a pull request: the dispatch event carries no pull request number, so the run fails. `ci/skip-changelog` remains a separate opt-out for changes that need no release-note entry. See the Changelog section of [AGENTS.md](AGENTS.md).

### Step 2: Merge to main

Merge your labeled PRs to the `main` branch. Merging does not prepare a release on its own.

### Step 3: Dispatch the release preparation

When `main` holds everything you mean to ship, run **Actions → Push on main → Run workflow** with `main` selected as the branch.

Leave **version** empty to have the labels on the pull requests merged since the last release decide it — that is the usual case. Fill it in to state the version yourself, the way infrahub and infrahub-sdk-python do for every release.

`trigger-push-stable.yml` then:

1. Resolves the version — from the input if you gave one, otherwise from the merged PR labels
2. Updates `pyproject.toml` with the new version, regenerates `uv.lock`, writes `infrahub_sync/provided_libraries.json` (`invoke adapters.provided-libraries`). The file states the version, so a bump without it fails `tests/test_provided_libraries.py`
3. Assembles `CHANGELOG.md` from the news fragments with towncrier, consuming them
4. Opens a `chore(release): {VERSION}` pull request from `release/{VERSION}` into `main`

If there are no news fragments, the run **fails** rather than cut a version with an empty changelog. Add a fragment — `housekeeping` is fine — and dispatch again. It also fails when the resolved version is already the latest tag: a dispatch is someone asking for a release, so having nothing to cut is reported rather than passed over.

### Step 4: Review and merge the release pull request

The release pull request is the reviewable artefact. Read the assembled `CHANGELOG.md` section in its diff — that is what users will read — and merge when it is right.

Merging it triggers `release-publish.yml`, which:

1. Reads the version back out of `pyproject.toml`
2. Creates the bare tag (for example `2.0.2`, not `v2.0.2`)
3. Publishes a GitHub Release whose body is the changelog section, with `infrahub_sync/provided_libraries.json` attached: the libraries that Sync provides to adapters and their versions. It refuses a file that states another version than the release

Publishing that Release triggers `trigger-release.yml`, which runs `workflow-publish.yml`:

1. Publishes `infrahub-sync` to PyPI
2. Builds, signs and publishes the image, and adds a "Container image" section to the release notes

The adapters are released in `opsmill/infrahub-sync-adapters`, not from this repository.

A release is only ever cut by merging a `release/*` pull request: `release-publish.yml` refuses to tag a commit that is not one, so a hand-edited version on `main` cannot publish anything on its own.

## Method 2: Manual GitHub release

Use this method when you want full control over the release timing and notes.

This is an escape hatch and bypasses the changelog: fragments under `changelog/` are left unconsumed and `CHANGELOG.md` is not updated, so the release notes are whatever you type into the GitHub UI. Prefer Method 1. Note also that `main` is protected — the version bump still has to go through a pull request.

### Step 1: Update the version

Update the version in `pyproject.toml`:

```bash
# Edit pyproject.toml and update the version field
uv lock
uv run invoke adapters.provided-libraries
```

Commit the changes on a branch and merge them through a pull request:

```bash
git switch -c chore/release-X.Y.Z
git add pyproject.toml uv.lock infrahub_sync/provided_libraries.json
git commit -m "chore(release): X.Y.Z"
git push origin chore/release-X.Y.Z
```

### Step 2: Create a GitHub release

1. Go to **Releases** → **Draft a new release**
2. Click **Choose a tag** and create a new tag matching your version (for example, `1.6.0`)
3. Set the target to `main` branch
4. Add a release title (for example, `1.6.0`)
5. Write release notes describing the changes
6. Click **Publish release**

This triggers the `trigger-release.yml` workflow, which publishes to PyPI.

## Method 3: Manual workflow dispatch

Use this for emergency releases or when you need to bypass the standard flow.

### Using the GitHub UI

1. Go to **Actions** → **Publish Infrahub Sync Package**
2. Click **Run workflow**
3. Configure the inputs:
   - `version`: The version string (for example, `1.6.0`) - optional, for labeling
   - `publish`: Set to `true` to publish to PyPI (default: `false`)
   - `runs-on`: OS for the runner (default: `ubuntu-22.04`)
4. Click **Run workflow**

### Using the GitHub CLI

```bash
gh workflow run workflow-publish.yml \
  --field version="1.6.0" \
  --field publish=true
```

**Important:** When using workflow dispatch, ensure `pyproject.toml` already has the correct version, as this method builds from the current code state.

## Release notes

Release notes are written by contributors, not generated from pull-request titles. Each pull request adds a news fragment under `changelog/`; towncrier assembles them into `CHANGELOG.md` when the release pull request is prepared, and `release-publish.yml` uses that section verbatim as the GitHub Release body.

The seven fragment types come from `[tool.towncrier]` in `pyproject.toml`: `security`, `removed`, `deprecated`, `added`, `changed`, `fixed`, `housekeeping`. See the Changelog section of [AGENTS.md](AGENTS.md) for how to add one.

Labels no longer shape the release notes — they only decide the version bump (see Step 1 above).

## Releasing Sync with the list of maintained adapters

From 3.0, the Sync package carries `infrahub_sync/maintained_adapters.json`: for each adapter that OpsMill maintains in `https://github.com/opsmill/infrahub-sync-adapters`, the name, the repository, the directory, the tag (`<name>/v<version>`) and the full commit SHA of the version that this Sync release installs. A start of the Sync API installs a listed version when a new deployment needs the Infrahub adapter, or when the active version came from the listed repository and directory and cannot run under the new Sync release. The list does not name the Infrahub adapter, which is part of the Sync package, so a start of a new deployment installs no adapter.

The list leaves out `ipfabricsync`: one of its libraries comes from another package index, so the check below, which reads the default package index, gives `adapter-library-no-wheel` for it.

A Sync release follows four steps:

1. The release branch fixes `infrahub_sync/provided_libraries.json`, the libraries and their versions that this Sync release provides to adapters.
2. A workflow of `opsmill/infrahub-sync-adapters` locks each adapter again against those versions, runs its tests, and tags each adapter whose lock changed.
3. The release pull request updates `infrahub_sync/maintained_adapters.json` with the new tags and commits. The check reads each listed adapter at its commit and runs `version_causes` under the libraries of `provided_libraries.json`, with the requirements that the package index gives for each locked wheel (`listed_version_causes` in `infrahub_sync/service/maintained_adapters.py`). A release whose list gives a cause is not published. `uv run invoke tests.tests-maintained-adapters` runs the check over the list; it reads GitHub and PyPI and fails on a cause, a skip or an empty selection. The job `maintained-adapters` of `workflow-tests.yml` runs that task on every release pull request (`release/*`), and on any pull request or push to `feature/v3-develop` that changes the list, `provided_libraries.json`, `uv.lock` or the check. No publish workflow runs it: a release by Method 2 or Method 3 opens no release pull request, so run the task before you publish one.
4. Sync is published to PyPI and the image is built, as in the methods above.

## Verifying a release

After publishing:

1. **Check PyPI**: Visit [pypi.org/project/infrahub-sync](https://pypi.org/project/infrahub-sync/) to confirm the new version is available
2. **Check GitHub Actions**: Ensure the publish workflow completed successfully
3. **Test Installation**:

```bash
pip install infrahub-sync==<new-version>
infrahub-sync --version
```

## Troubleshooting

### No release pull request was opened

Preparing a release is skipped when:

- The push is the merge of a `release/*` pull request (prevents recursive releases)
- The commit author is `opsmill-bot` with a `chore` prefix (same, for the older scheme)
- No version bump is detected (no labeled PRs since last release)
- Changes are only in the `docs/` directory
- There are no news fragments under `changelog/` — there is nothing to release

The last case is the common one after a run of `ci/skip-changelog` pull requests. Add a fragment (`housekeeping` is fine) and dispatch again.

### The release pull request failed to prepare

`trigger-push-stable.yml` fails rather than skips when a news fragment exists but is empty or whitespace-only — it would otherwise render as a changelog heading with nothing under it. The error names the file: fill it in or delete it.

### The PyPI upload failed

Common causes:

- `PYPI_TOKEN` secret is missing or invalid
- Version already exists on PyPI (versions cannot be overwritten)
- Network issues during upload

To retry, use the manual workflow dispatch method.

### Version not bumped correctly

Ensure PRs have appropriate labels before merging. If labels are missing, the version drafter may not calculate a new version.

## Workflow files reference

| Workflow | Type | Purpose |
|----------|------|---------|
| `changelog-check.yml` | None (`pull_request` trigger commented out) | Requires a news fragment on each pull request into `main` once its trigger is restored; a manual dispatch has no pull request to check and fails |
| `release-label-check.yml` | PR into `main` (`pull_request_target`) | Requires exactly one `changes/*` release bump label; runs as defined on `main`, so changes to it apply only after merge |
| `trigger-push-stable.yml` | Dispatched on `main` | Resolves the version, bumps `pyproject.toml`, assembles the changelog, opens the release pull request |
| `release-publish.yml` | Push to `main` | Tags and publishes the GitHub Release when a `release/*` pull request lands |
| `trigger-release.yml` | GitHub Release published | Invokes the publish workflow |
| `workflow-publish.yml` | Reusable (`workflow_dispatch`) | Builds and publishes the package and the image, and adds the image section to the release notes; invoked by `trigger-release.yml` |
