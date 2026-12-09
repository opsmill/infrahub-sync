---
title: "Changelog and releases"
---

## Changelog and releases

Release notes are written by contributors, not generated from PR titles. Every pull request must add a news fragment under `changelog/`, including pull requests into `feature/v3-develop`. The `changelog-check.yml` workflow that enforces this for `main` is disabled at present: its `pull_request` trigger is commented out, and a manual dispatch fails because it has no pull request to check. Reviewers check for the fragment.

Create one with towncrier, naming it after the issue or PR number:

```bash
uv run --extra dev towncrier create -c "Short description of what changed." 123.fixed.md
```

The file must be a direct child of `changelog/` named `<id>.<type>.md`. The seven types are configured in `[tool.towncrier]` in `pyproject.toml`:

`security`, `removed`, `deprecated`, `added`, `changed`, `fixed`, `housekeeping`

Use `+` as the id for a change with no issue number (`+short-slug.housekeeping.md`). Nested paths and unknown types are ignored by towncrier, so reviewers reject them rather than let an entry vanish at release time (`changelog-check.yml` rejects them too once its trigger is restored). A fragment that is empty or whitespace-only fails the release build, which names the file.

Label a pull request `ci/skip-changelog` when it needs no entry, for example a dependency bump or a typo fix. Dependabot applies that label itself.

Every normal pull request into `main` must also carry exactly one release-intent label — `changes/major`, `changes/minor`, or `changes/patch` — and `release-label-check.yml` fails the PR if it does not. These labels alone determine the version bump. Dependabot and `update-infrahub-sdk.yml` apply `changes/patch` themselves; generated `chore(release):` pull requests are exempt because they apply, rather than introduce, that release intent.

**Versions and `CHANGELOG.md` are never edited manually.** For a V2 release from `main`, merging does not prepare the release: dispatch `trigger-push-stable.yml` from Actions with `main` selected, which opens a `chore(release)` pull request carrying the version bump and the changelog assembled from the fragments it consumes. Merging that pull request creates the tag and publishes the GitHub Release. Do not bump `pyproject.toml`, edit `CHANGELOG.md`, or create tags yourself. See [RELEASING.md](../../RELEASING.md).

The container image is published to `registry.opsmill.io/opsmill/infrahub-sync` by `ci-docker-image.yml`, for linux/amd64 and linux/arm64, signed and with SBOMs attached. A release publishes it, and a maintainer can dispatch it by hand; see [`dev/guides/publishing-an-image.md`](../guides/publishing-an-image.md). The operator deployment is the root `docker-compose.yml`; the development stack is `development/docker-compose.yml`.
