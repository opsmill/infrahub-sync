# Outline: Python client reference

- Path: `docs/docs/reference/python-api.mdx`. Page type: reference. Title becomes "Python client reference". Work type: rewrite. Plan entry: plan.txt lines 3702 to 3746. Target 150 to 250 lines; before 211; after about 190.
- Gate summaries (no user available): audit found 32 of 75 public methods documented and a code sample with a find-and-replace error (`configuration=sync configuration`). Scope: the plan entry. Left out: task examples (registering, planning, credentials) belong in `automate/python-client.mdx`, which exists.
- Sections: create a client (arguments, environment, version check); rules that decide the arguments (idempotency key, reason, `list_*` and `iter_*`, short names); one method table per group (service, sync configurations, syncs and plans, schedules and events, stored credentials, adapters, own account, accounts) with method, route and CLI command; request and result types; how `wait_for_run` ends; exceptions.
- Source: method list extracted from `infrahub_sync/client/client.py` with `ast` (75 public methods in `SyncClient`, 2026-12-10), routes from the decorators in `infrahub_sync/service/*.py`, CLI names from `infrahub_sync/cli*.py`, exceptions from `infrahub_sync/client/errors.py`.
- Not generated: the plan asks whether the tables can be generated from the client code; not decided (question in the questions file).
- Open: the version check statement differs between this page and the HTTP API reference (TODO in the page).
