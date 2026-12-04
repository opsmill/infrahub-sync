# Implementation plan for delegated account roles

**Branch** `034-delegate-account-roles`. [Specification](spec.md) · [Research](research.md) · [Storage](data-model.md) · [Contracts](contracts/authorization.md) · [Acceptance walkthrough](quickstart.md).

## Summary

Authorize named operations in the Sync service. Keep the existing administrator flag for compatibility and protected-account bootstrap. Add a fixed role catalog, direct assignments and independently approved requests for elevated grants. A route or background admission must declare whose current authority permits the operation. Frontend and CLI consume the same effective operations and display account names.

## Technical context

Python remains 3.10–3.13 for the base package and 3.11–3.13 for the service profile. Extend FastAPI, Pydantic, Typer, the existing HTTP client, React frontend, SQLite/PostgreSQL product projection and Prefect scheduling integration. No new runtime dependency. Role sets are bounded by eight ordinary roles. Return all roles for one account in a single bounded store lookup. Page grant requests with the existing cursor pattern.

## Constitution check

| Principles | Before design | After design and verification |
| --- | --- | --- |
| I–II, deliberate writes and retry safety | Preserve approval policy, target, checksum, locks and replay binding. | Role checks precede side effects and replay responses. Plan schedules take the read-only path. Test refusal, retry, queued start and partial-write recovery. |
| III–IV, adapter symmetry and typed boundaries | Use registered-adapter management and the existing credential reference. | Enumerated roles/actions on HTTP, clients and store. No change to adapter execution protocol. |
| V–VI, tests and trust boundaries | Enforce authority in the service, preserve secret release only to worker. | Exercise actual HTTP requests, both databases and worker admission. Report refusals with fixed fields and no raw package, password or token. |
| VII, simplicity | Use existing accounts, events, UI and package format. | No generic policy engine or connection registry. Ship adapters integration against 031 rather than duplicate it. |

## Project structure and delivery

1. **Foundation and US1.** Add a typed role catalog in `infrahub_sync/service/permissions.py`. Add storage and migrations per the data model. Expand both principal resolution paths. Centralize operation checks at routes and work admission, including package validation before destination access. Explicitly classify every existing route, including public, bootstrap, personal, operator and internal routes. Default undeclared protected operations to refused. In the first deliverable administrators can assign ordinary roles and a Configuration Manager can publish. Deploy the changed default for existing non-admins only together with the role checks on all existing endpoints.
2. **US2.** Reuse the credential route permission hook. Expose safe credential metadata to Configuration Managers for selection. Adapt 031 install/update and activation entry points after integrating its contract on the implementation branch. Gate both CLI/UI and HTTP. Keep unrelated deployment/source administration restricted unless essential to the install operation.
3. **US3.** Replace the owner-or-admin path for human runs. Evaluate cancel using the persisted active stage under concurrency control. Recheck before any replay. Bind read-only verify to Approver or Applier, since it contacts a destination and may change verification evidence. Permit withdrawal of an unapplied plan to Planner or Administrator. Combined sync requires Applier and retains its approval-policy refusal. Treat verification-stage cancellation like verification. Preserve ordinary conflict/error responses after authorization.
4. **US4.** Add single-role grants, removals and pending requests. Use store transactions for actor and target checks, decision, grant and event. Keep account creation at zero roles for non-admin managers, and require explicit grants afterward. Restrict destructive account administration, password resets and legacy set-level routes by target as specified in the contract. Show pending and effective access separately in CLI, HTTP client and Accounts page.
5. **US5.** Extend the schedule's operation, record the enabling account in the existing owner field and use current authority at admission, including queued starts. Persist a paused state and reason with the skipped-start event, then reconcile Prefect. Change and resume validate the effective settings under the schedule revision lock. Preserve explicit default-branch consent. A manual resume uses its caller. An automatic check/resume reads the last admitted write-stage actor (including a manual takeover), validates that actor at both steps and records the system actor separately. A loss leaves the interrupted run available for manual recovery.
6. **Cross-cutting.** Extend `GET /me`, the shared Python HTTP client, Typer CLI, generated frontend types, page and action visibility, and operator documentation. Handle a stale open page by surfacing the server's 403 and refreshing displayed rights. Update actor and refusal text that currently assumes an administrator.

## Integration, rollout and verification

Coordinate the adapter task with feature 031. Validate all other stories against the current base independently. Ship policy conversion and role-aware API/worker as one compatible deployment, quiescing new admissions during upgrade. Save a product-store backup before migration. On rollback stop admission and restore a matching service, worker and store backup after reviewing intervening operations. A downgrade to the old broad non-admin rules changes the security policy.

Exercise unit policy truth tables and HTTP authorization with actual sessions and tokens, historical store fixtures on SQLite/PostgreSQL, scheduler and resume integration, frontend action visibility and CLI client error mapping. Run the repository format, lint, CLI sanity, offline unit and documentation gates; opt-in integration uses disposable destinations only. No live sync is required for preparation.

## Complexity tracking

The grant-request lifecycle exists to separate delegated administration from authority to elevate. Each pending request names one account and one role. The new schedule mode is necessary to deliver the approved Planner journey because the existing scheduler always submits a write.
