# Outline: Python client reference

- Path: `docs/docs/reference/python-api.mdx`. Page type: reference. Work type: smaller update after an earlier rewrite (corrections from a check of every statement against the code). Plan entry: plan.txt lines 3702 to 3746. Length: 192 before, 213 after (target 150 to 250).
- Placement: Reference section, as the navigation map says for look-up material; noun-phrase title.

## Gate summaries (no user available)

Triage: smaller update; the page exists and its framing is settled by the plan entry. Route: audit, then outline, then draft.
Audit (whole page read): every method row, route and CLI name was compared with `infrahub_sync/client/client.py`, `errors.py`, `models.py`, `cli*.py` and the service routes. Findings: `take_over_schedule` row said administrator (service accepts every account except `worker`: `service/schedules.py` 849-872, 1186-1189, `account_roles.py` 69-98); the idempotency rule said "required except stored credentials" (also optional for adapter methods, `change_account_role`, `decide_role_request`); the version check was said to apply to requests that need a token (it applies to every method except `get_version` and `get_health`, `client.py` 2097-2103); `plan` and `sync` checks missing (781-793); `wait_for_run` table left out `interrupted` and a completed execution with a failed outcome (1920-1933); `create_schedule` is not sync-only (`models.py` CreateScheduleRequest `operation`); `get_artifact` has no CLI command; `wait_for_destination_check` does not raise; no role was named for any group; several rows used `(...)` for arguments; request types were listed by name only; `ConfigsAPIError` fields `credentials` and `findings` missing; the test `tests/client/test_public_surface.py` line 48 needs the sentence "HTTP provides no transport encryption for bearer credentials".
Comparable docs (Stripe API reference, uv CLI reference, FastAPI): one table per resource with name, what it does and the identifier; the roles go in the lead of each group. Sections keep this shape.
Scope: correct every wrong or missing statement above and add the argument lists, the roles and a request type table. Left out: task steps (they belong to `automate/python-client.mdx`), field lists of results (HTTP API reference).
Rules read since the last gate: all files in the Start, Research, Plan and Draft rows of the table in SKILL.md (gate-discipline, step-0-triage, step-0.5-detect-repo, step-1-preflight, step-2-audit, step-2.7-content-audit, domain-lifecycles, no-customer-pii, corrections-ledger, step-3-outline, docs-navigation-map, product-terminology, step-4-create-files, voice-and-tone, actors-and-causality, right-altitude, explain-and-describe, steps-vs-sections, failure-modes, checking-prose). Not read: overview-page-content, comparison-page (the page is a reference page, not an overview or a choice page); step-2.5-spec-review (no recommendations doc).

## Sections (anchors kept)

Create a client; Rules that decide the arguments; Service; Sync configurations; Syncs and plans; Schedules and events; Stored credentials; Adapters and adapter sources; Your own account and its API tokens; Accounts; Request and result types (now a table); How `wait_for_run` ends; Exceptions.

Sources: client.py, errors.py, models.py, account_roles.py, route_permissions.py, service/account_routes.py, service/account_actions.py 525-546, 677-690, 896-897, sync-http-api.mdx permission tables (lines 243-268, 1476-1488).
