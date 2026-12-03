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
- For the adapter packages: a PyPI administrator of OpsMill has created the PyPI project `infrahub-sync-<name>` of each adapter project under `adapters/`, and the `PYPI_TOKEN` secret can upload to each of them. A token that is limited to the `infrahub-sync` project cannot. Without this, the upload of the adapter packages fails (see [Releasing one maintained adapter](#releasing-one-maintained-adapter))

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
2. Updates `pyproject.toml` with the new version, regenerates `uv.lock`, writes `infrahub_sync/provided_libraries.json` (`invoke adapters.provided-libraries`), and runs `uv lock` in each project under `adapters/` (`invoke adapters.lock`). Each adapter lock records the version of `infrahub-sync` and holds each library that Sync provides at the version that the file states, and the file states the version, so a bump without them fails the `adapters` CI job and `tests/test_provided_libraries.py`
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
2. Publishes the package `infrahub-sync-<name>` of each adapter project under `adapters/` whose version PyPI does not hold yet. A version that an adapter release or an earlier Sync release published is left as it is
3. Builds, signs and publishes the image, and adds a "Container image" section to the release notes
4. Adds a "Maintained adapters" section to the release notes, described in [Release notes](#release-notes), and attaches the adapter list of the image of each processor type, `image_adapters.linux-amd64.json` and `image_adapters.linux-arm64.json`. It refuses a list whose adapters or versions are not those of the adapter projects at the release tag

A release is only ever cut by merging a `release/*` pull request: `release-publish.yml` refuses to tag a commit that is not one, so a hand-edited version on `main` cannot publish anything on its own.

## Method 2: Manual GitHub release

Use this method when you want full control over the release timing and notes.

This is an escape hatch and bypasses the changelog: fragments under `changelog/` are left unconsumed and `CHANGELOG.md` is not updated, so the release notes are whatever you type into the GitHub UI. Prefer Method 1. Note also that `main` is protected — the version bump still has to go through a pull request.

### Step 1: Update the version

Update the version in `pyproject.toml`:

```bash
# Edit pyproject.toml and update the version field
uv lock
uv run invoke adapters.provided-libraries adapters.lock
```

Commit the changes on a branch and merge them through a pull request:

```bash
git switch -c chore/release-X.Y.Z
git add pyproject.toml uv.lock adapters/*/uv.lock infrahub_sync/provided_libraries.json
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

After the image is published, `workflow-publish.yml` adds a "Maintained adapters" section to the notes of a Sync release:

- The adapter versions that the image carries, as `/opt/infrahub-sync/image_adapters.json` in the image of each processor type lists them. A version that differs between linux/amd64 and linux/arm64 is shown for each.
- The released adapter versions that this release no longer runs. These are the versions of the adapter releases, at the tags `adapters/<name>/<version>`. Each one is checked with the file attached to its GitHub release (the `py3-any` file, or the linux/amd64 file) and with `provided_libraries.json` of this release, by the rule that refuses a run: the declaration does not include this Sync version, or a carried library requires a version of a library that this release does not provide. Each version is shown with the cause that a run reports.

`invoke release.adapter-notes-section` writes the section. A version that only a Sync release published to PyPI has no adapter release and is not checked. No check runs before an upgrade; an administrator reads this section (spec 031, decision K).

## Releasing one maintained adapter

A maintained adapter is a project under `adapters/`. Releasing one adapter changes the version of that adapter only: the Sync version, the image and the other adapters stay as they are. An administrator then installs the new version from an adapter source of this repository, at its release tag; a site with no network installs the attached adapter file with `infrahub-sync adapters install --file FILE --allow-reserved-name`; or the administrator waits for the next image, which carries it.

### Prerequisite

A PyPI administrator of OpsMill creates the PyPI project `infrahub-sync-<name>` for the adapter, and lets the `PYPI_TOKEN` secret upload to it. The adapter packages use the same mechanism as `infrahub-sync`: `uv build`, then `uv publish` with that token.

### The release tag

The release tag of one adapter version is `adapters/<name>/<version>`, for example `adapters/netbox/1.5.0`. It never starts with a digit, so it is never read as a tag of Sync: `trigger-push-stable.yml` reads the previous Sync tag among the tags that start with a digit, `release-publish.yml` ignores a tag that is not a version, and `trigger-release.yml` does not publish Sync for a release at an adapter tag.

### Step 1: Change the version of the adapter

Through a pull request into `main`, set the new version in `adapters/<name>/pyproject.toml` (`[project] version`) and in `adapters/<name>/infrahub-sync-adapter.json` (`version`). The version is a canonical PEP 440 version with no epoch, no local part and no development part: the image gives its own adapter files the development version `<version>.dev0+g<checksum>`. A pre-release version, such as `1.5.0rc1`, gives a GitHub pre-release.

### Step 2: Dispatch the adapter release

Run **Actions → Release one adapter → Run workflow** with `main` selected as the branch, the adapter, and the version of Step 1. `trigger-adapter-release.yml` then:

1. Refuses a branch other than `main`, an adapter that is not a project under `adapters/`, a version that differs from the version of the project or of its declaration, and a tag that exists already (`invoke release.check-adapter-release`)
2. Builds the prebuilt adapter files with the build code of the worker (`infrahub-sync adapters build`), for linux_x86_64 and linux_aarch64 and for the Python of the image (`cp313`), with `https://jawah.github.io/urllib3.future/isolation/simple/` as an additional package index. An adapter that carries no compiled library gives one `py3-any` file, attached once
3. Publishes `infrahub-sync-<name>` to PyPI through `workflow-publish.yml`, which builds no image in this mode. When PyPI holds that version already, it is not uploaded again
4. Creates the tag `adapters/<name>/<version>` and a GitHub release at it, with the prebuilt adapter files attached. The release never becomes GitHub's latest release, because `workflow-publish.yml` reads the latest release to decide the `latest` tag of the image

A refused check or build stops the run before anything is published. When the PyPI upload fails, no tag is created; dispatch again after the cause is fixed.

### Installing a released adapter version

An administrator installs the version from an adapter source with the address `https://github.com/opsmill/infrahub-sync` (or the clone address `https://github.com/opsmill/infrahub-sync.git`), the reference `adapters/<name>/<version>` and the directory `adapters/<name>`. At a site with no network, the administrator downloads the attached file for the processor type of the image on a computer with network, copies it to the site, and installs it with the option `--allow-reserved-name`, because the name of a maintained adapter is reserved:

```bash
infrahub-sync adapters install --file netbox-1.5.0-py3-any.adapter.zip --allow-reserved-name \
  --reason "NetBox adapter 1.5.0, from the release adapters/netbox/1.5.0"
```

Without the option, the install is refused with `adapter-name-reserved`. With it, Sync does not check where the file comes from: the command prints a warning, and the history entry and the event record the install as a prebuilt file under a reserved name.

From a source, a name that the image carries is installed only from an adapter source with this address, at a tag of this repository, never at a commit identifier alone. Any tag of the repository is accepted, a Sync release tag (`3.1.0`) included: a version that only a Sync release published has no adapter tag, and is installed at the tag of that Sync release.

### Releasing Sync after an adapter release

When **version** is left empty, `trigger-push-stable.yml` computes the next version with `patrickjahns/version-drafter-action`. That action counts from the most recently published GitHub release, which can be an adapter release, and it reads the version out of the adapter tag: after `adapters/netbox/1.5.0` it would compute `1.5.1` for Sync. The workflow refuses to prepare a release in that case and asks for the version. Fill in **version** when you dispatch the release preparation after an adapter release.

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
| `trigger-release.yml` | GitHub Release published | Invokes the publish workflow; does nothing for a release at an adapter tag |
| `workflow-publish.yml` | Reusable (`workflow_dispatch`) | Builds and publishes the package, the adapter packages and the image, and adds the image and adapter sections to the release notes; invoked by `trigger-release.yml`, and by `trigger-adapter-release.yml` for one adapter package |
| `trigger-adapter-release.yml` | Dispatched on `main` | Releases one maintained adapter: checks it, builds its prebuilt files, publishes its package, and creates its tag and GitHub release |
