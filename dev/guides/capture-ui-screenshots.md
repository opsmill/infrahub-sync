---
title: "Capture web interface screenshots"
---

The web interface images in the user guide, such as those in
[Use the web interface](../../docs/docs/introduction/web-interface.mdx), come from the current frontend, captured by Playwright with fixed illustrative API responses. The capture uses a local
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

Check that every documented screen still renders with the fixed sample data:

```bash
uv run invoke docs.screenshots
```

Regenerate the images in `docs/docs/media/web-interface/`:

```bash
uv run invoke docs.screenshots --update
```

The task also honors `UPDATE_DOCS_SCREENSHOTS=1`, matching the Infrahub screenshot workflow.

The task starts the frontend development server, signs in with a synthetic account and opens each
screen the way a user reaches it: it selects buttons, fills forms and drops a sync configuration
file, but never submits a form that would change data. It checks a visible label on each screen,
then captures it. The screens are grouped by area in `scripts/capture_ui_screenshots.py`:
configurations, runs, schedules, adapters, credentials, accounts and health. The task pins the
browser to a light theme, a fixed clock and a 1200-pixel width.

Sample responses live in `scripts/ui_screenshot_fixtures.json`, and the dropped file is
`scripts/ui_screenshot_configuration.yml`. The browser intercepts `/api/` requests, so the sample
account and credential names never reach a service. The sample API answers reads, sign-in, the
check of a configuration file and the next starts of a cadence. Any other request, including a
background poll that the sample does not model, makes the task fail and leaves the published
images unchanged. Update the fixtures when the documented workflow changes, then review the
images and the text in the user guide together.
