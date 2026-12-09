---
title: "Capture web interface screenshots"
---

The images in [Use the web interface](../../docs/docs/introduction/web-interface.mdx) come from the current
frontend, captured by Playwright with fixed illustrative API responses. The capture uses a local
frontend development server and needs no Sync service, database, credentials or network data.

## Set up

From the repository root, install the screenshot dependency and the frontend dependencies:

```bash
uv sync --extra dev --extra prefect --extra service --extra screenshots
cd frontend && pnpm install --frozen-lockfile
cd ..
uv run --extra screenshots playwright install chromium
```

Python 3.11–3.13 is required for the full development profile. If you already have Chrome, you
can pass `--channel chrome` to the Invoke task instead of installing Playwright's Chromium.

## Check or update

Check that the seven pages still render with the fixed sample data:

```bash
uv run invoke docs.screenshots
```

Regenerate the seven images in `docs/docs/media/web-interface/`:

```bash
uv run invoke docs.screenshots --update
```

The task also honors `UPDATE_DOCS_SCREENSHOTS=1`, matching the Infrahub screenshot workflow.

The task starts the frontend development server, signs in with a synthetic account, checks each screen, and then captures
the configuration list and detail, runs list and plan-ready run, plan review, credentials, and
accounts. It pins the browser to a light theme, a fixed clock and a 1200-pixel width. Sample
responses live in `scripts/ui_screenshot_fixtures.json`; the browser intercepts `/api/` requests,
so the sample account and credential names never reach a service. Update the fixtures when the
documented workflow changes, then review the images and the text in the user guide together.
