# Outline: HTTP API reference

- Path: `docs/docs/reference/sync-http-api.mdx` (path and sidebar entry kept). Page type: reference. Title changes from "Sync HTTP API" to "HTTP API reference". Work type: reorganizing an existing page. Plan entry: plan.txt lines 3649 to 3700. Before: 2,736 lines. After: about 2,470 lines. The plan expects a long page of about 60 routes without installation steps, storage internals and task steps.
- Gate summaries (no user available): the audit found installation and start-up steps (lines 40 to 69 and 916 to 1073), a "Terms" section that defines words the Glossary defines, a link to the removed Prefect remote run, port 8000 in the examples, the token on the command line, and the shared rules at the end of the page, after the routes. Scope: the plan entry's scope, done as a restructuring and not as a line-by-line rewrite of the 60 route entries, which already hold the fields, statuses and codes.
- Done:
  - New introduction: what the API is, where it is served, how to authenticate, link to the Glossary and to the task page "Call the Sync HTTP API".
  - Shared rules first: "Idempotency and retries", "Write safety and reconciliation", "Errors and retained state" moved before the route groups (anchors kept).
  - Installation, service flow deployment, worker start and API start moved to `dev/knowledge/service-from-source.md` (contributor documentation). The environment variable tables on the page were already in `reference/service-settings.mdx`; the admin account table is replaced by a link to it.
  - Examples: one request example per group is kept (create a plan); the verify, apply, resume, read-plan and read-problems examples are removed; the remaining example uses `$SYNC_URL` and a private `curl` configuration file as `automate/http-api.mdx` does.
  - The link to the Prefect remote run is removed.
- Not done:
  - "Run and plan resources" (`reference/cache-layout.mdx`) stays a separate page: the plan's own decision text keeps it in this pull request, `tests/test_developer_pages_sidebar.py` requires it in the sidebar, and several pages link its anchors. The "Related" section links to it.
  - Generation of the route list from `/api/openapi.json` (open question 17 of the plan).
  - Resume and health sections are still long: the plan moves their task content to "Recover a failed sync" and "Check health", whose route entries stay here.
  - No line-by-line subject and verb walk of the retained route sections; the walks cover the new and changed prose only.
